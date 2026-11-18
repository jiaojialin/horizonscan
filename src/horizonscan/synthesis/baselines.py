"""Evaluation baselines A and B (plan section 7)."""
from __future__ import annotations

from typing import Any

from ..llm import LLM
from ..schemas import Profile, Run
from .generator import RULES, Draft


def prompt_only(profile: Profile, run: Run, llm: LLM) -> dict[str, Any]:
    """A. One LLM call, no retrieval, no checks. Citations are whatever IDs or URLs the model gives."""
    window = f"{run.window_start:%Y-%m-%d} to {run.window_end:%Y-%m-%d}"
    prompt = (
        f"Write a research digest on this topic for the period {window}.\n"
        f"Topic: {profile.name}\nScope: {profile.scope}\nInclude: {profile.include}\nExclude: {profile.exclude}\n\n"
        "Give an executive summary of 2 to 4 sentences, a one-sentence summary per theme (invent short theme IDs "
        "such as t1, t2), update bullets grouped by theme, and a technology map. Put a source identifier in "
        "chunk_ids for every claim: an arXiv ID written as arxiv:NNNN.NNNNN, a GitHub repo written as "
        "github:owner/name, or the full URL of a post."
    )
    res = llm.call("baseline", prompt, schema=Draft, run_id=run.run_id, stage="synthesis", step="baseline_prompt_only")
    return res.parsed.model_dump()


def rag_single(evidence: str, run: Run, llm: LLM) -> dict[str, Any]:
    """B. One LLM call over the same retrieved chunks, no ToT, no checks."""
    prompt = ("Write the final digest from the evidence: an executive summary of 2 to 4 sentences, a one-sentence "
              "summary per theme, update bullets grouped by theme (at most 5 per theme), and a technology map.\n"
              f"{RULES}\n\nEVIDENCE:\n{evidence}")
    res = llm.call("baseline", prompt, schema=Draft, run_id=run.run_id, stage="synthesis", step="baseline_rag_single")
    return res.parsed.model_dump()
