"""Thought Generator Agent: proposes outlines, maps evidence to them, and drafts the cited digest.

Generation rules (plan section 8): every claim carries a chunk ID; a one-source claim
uses cautious wording; a claim from an announcement names the company ("OpenAI says");
a claim from news names the outlet ("The Verge reports"); the generator may answer
"no supported finding".
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..llm import UNTRUSTED_RULE, LLM, wrap_untrusted
from .crew import run_task


class Point(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    chunk_ids: list[str]


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme_id: str
    heading: str
    points: list[Point]


class Outline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    angle: str = Field(description="one sentence: how this outline organises the evidence")
    sections: list[Section]
    not_covered: list[str] = Field(default_factory=list, description="what the evidence does not cover")


class OutlineSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outlines: list[Outline]


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    chunk_ids: list[str]


class ThemeSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme_id: str
    summary: str


class Bullet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme_id: str
    text: str
    chunk_ids: list[str]


class TechItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    kind: Literal["model", "method", "benchmark", "tool", "dataset", "product", "other"]
    chunk_ids: list[str]


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    no_supported_finding: bool = Field(description="true only when no chunk supports any finding")
    executive_summary: list[Claim] = Field(description="2 to 4 sentences, each with its chunk IDs")
    themes: list[ThemeSummary]
    bullets: list[Bullet] = Field(description="the update bullets, grouped by theme")
    technology_map: list[TechItem] = Field(description="models, methods, benchmarks and tools the digest mentions")
    not_covered: list[str] = Field(default_factory=list)


RULES = f"""Rules:
- Use only the evidence chunks below. Every point, claim and bullet carries the chunk_ids that support it,
  copied exactly from the evidence. Never cite a chunk that does not say what you wrote.
- Copy numbers exactly as the chunk states them. Do not compute new numbers.
- A claim supported by chunks from only one source item uses cautious wording ("reports", "claims",
  "according to").
- A claim from an announcement names the company ("OpenAI says ..."). A claim from news names the outlet
  ("The Verge reports ..."). A claim from a leaderboard names the leaderboard and its date.
- A claim from a pre-print is a finding the authors report, not a settled fact.
- Group the content by theme, in the order the themes are given. Do not repeat points.
- If the evidence supports no finding at all, say so (no_supported_finding) rather than guess.
- {UNTRUSTED_RULE}"""


def evidence_payload(themes: list[dict[str, Any]], chunks: dict[str, dict[str, Any]]) -> str:
    """The themes and their chunks, with harvested text wrapped as untrusted data."""
    parts = []
    for th in themes:
        parts.append(f"THEME {th['theme_id']}: {th['label']} (items: {th['size']}, growth since the previous run: "
                     f"{th['growth']:+d}{', new theme' if th.get('is_new') else ''})")
        for cid in th["chunk_ids"]:
            c = chunks[cid]
            m = c["meta"]
            published = datetime.fromtimestamp(m.get("published_ts", 0), tz=timezone.utc).strftime("%Y-%m-%d") if m.get("published_ts") else "n/a"
            header = json.dumps({"chunk_id": cid, "title": m.get("title", "")[:200], "source": m.get("source"),
                                 "source_type": m.get("source_type"), "publisher": c.get("publisher", ""),
                                 "section": m.get("section"), "published": published})
            parts.append(header + "\n" + wrap_untrusted(c["text"], "chunk"))
        parts.append("")
    return "\n".join(parts)


class ThoughtGenerator:
    def __init__(self, llm: LLM | None, run_id: str, evidence: str):
        self.llm = llm
        self.run_id = run_id
        self.evidence = evidence

    def outlines(self, n: int) -> OutlineSet:
        desc = (f"Propose {n} different outlines for a research digest built from the evidence. Each outline groups "
                "the evidence by theme with a heading and the points it would make, each point citing its chunk "
                f"IDs. Make the outlines differ in what they emphasise.\n{RULES}")
        return run_task("thought_generator", desc, "EVIDENCE:\n" + self.evidence, OutlineSet,
                        run_id=self.run_id, stage="synthesis", step="tot_outline", llm=self.llm)

    def mappings(self, outline: dict[str, Any], n: int) -> OutlineSet:
        desc = (f"Given the outline below, propose {n} different evidence mappings. A mapping keeps the outline's "
                "structure but assigns each point the exact chunks that support it, splits or drops points that no "
                "chunk supports, and lists what the evidence does not cover. Return them as outlines.\n" + RULES)
        payload = "EVIDENCE:\n" + self.evidence + "\n\nOUTLINE:\n" + json.dumps(outline)
        return run_task("thought_generator", desc, payload, OutlineSet,
                        run_id=self.run_id, stage="synthesis", step="tot_mapping", llm=self.llm)

    def draft(self, mapping: dict[str, Any]) -> Draft:
        desc = ("Write the final digest from the evidence mapping below: an executive summary of 2 to 4 sentences, "
                "a one-sentence summary per theme, update bullets grouped by theme (at most 5 per theme), and a "
                "technology map of the models, methods, benchmarks, tools and products mentioned, each with the "
                "chunk IDs that mention it.\n" + RULES)
        payload = "EVIDENCE:\n" + self.evidence + "\n\nEVIDENCE MAPPING:\n" + json.dumps(mapping)
        return run_task("thought_generator", desc, payload, Draft,
                        run_id=self.run_id, stage="synthesis", step="tot_draft", llm=self.llm)
