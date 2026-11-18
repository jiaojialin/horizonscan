"""Critic Agent: scores each branch on the rubric and checks each claim against its cited chunk.

The Critic scores Factuality, Completeness and Logical flow from 0 to 1 in steps of 0.1
and returns a verdict per claim. Code computes the weighted total itself instead of
trusting the Critic's sum. A branch below the threshold, or one with a contradicted
claim, is pruned.
"""
from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..config import get_config
from ..llm import UNTRUSTED_RULE, LLM
from .crew import run_task


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim: str = Field(description="the claim or point, quoted briefly")
    chunk_ids: list[str]
    verdict: Literal["supported", "unsupported", "contradicted"]


class CriticScore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    factuality: float
    completeness: float
    logical_flow: float
    verdicts: list[Verdict]
    comment: str = Field(description="one or two sentences on the main weakness")


RUBRIC = """Rubric (score each criterion from 0 to 1 in steps of 0.1):
- Factuality (weight 0.5). 1.0: every claim is supported by its cited chunk; for an outline or a mapping, every
  point matches what its chunks say. 0: most claims are unsupported. A claim that contradicts its chunk is
  marked contradicted.
- Completeness (weight 0.3). 1.0: covers each selected theme and its main items, and says what the evidence does
  not cover. 0: leaves out a selected theme or its main items.
- Logical flow (weight 0.2). 1.0: grouped by theme, no repeats, and the summary matches the bullets. 0: out of
  order or repetitive, or the summary contradicts the bullets.
For every claim or point, give a verdict: supported, unsupported or contradicted, with the chunk IDs it cites.
A claim that cites a chunk ID not in the evidence is unsupported. """ + UNTRUSTED_RULE


def snap(x: float) -> float:
    return round(min(1.0, max(0.0, float(x))) * 10) / 10


def weighted_total(score: CriticScore) -> float:
    w = get_config().tot["rubric"]
    return round(snap(score.factuality) * w["factuality"] + snap(score.completeness) * w["completeness"]
                 + snap(score.logical_flow) * w["logical_flow"], 4)


def claims_of(content: dict[str, Any]) -> list[dict[str, Any]]:
    """Every claim-like unit in an outline, mapping or draft, with its chunk IDs."""
    out = []
    for sec in content.get("sections", []):
        out += [{"text": p["text"], "chunk_ids": p.get("chunk_ids", [])} for p in sec.get("points", [])]
    out += [{"text": c["text"], "chunk_ids": c.get("chunk_ids", [])} for c in content.get("executive_summary", [])]
    out += [{"text": b["text"], "chunk_ids": b.get("chunk_ids", [])} for b in content.get("bullets", [])]
    return out


def citation_density(content: dict[str, Any], known: set[str]) -> float:
    """Valid citations per claim: the tie-breaker between branches with near-equal scores."""
    claims = claims_of(content)
    if not claims:
        return 0.0
    return round(sum(len([c for c in cl["chunk_ids"] if c in known]) for cl in claims) / len(claims), 4)


class Critic:
    def __init__(self, llm: LLM | None, run_id: str, evidence: str):
        self.llm = llm
        self.run_id = run_id
        self.evidence = evidence

    def score(self, content: dict[str, Any], depth: int) -> CriticScore:
        kind = {1: "outline", 2: "evidence mapping", 3: "final digest draft"}.get(depth, "branch")
        # The description and the evidence come first and are the same for every Critic call in a run,
        # so prompt caching reuses that prefix; only the branch at the end changes.
        desc = f"Score the branch at the end of the input against the evidence.\n{RUBRIC}"
        payload = f"EVIDENCE:\n{self.evidence}\n\nBRANCH TO SCORE ({kind}):\n{json.dumps(content)}"
        return run_task("critic", desc, payload, CriticScore, run_id=self.run_id, stage="synthesis",
                        step=f"critic_d{depth}", llm=self.llm)
