"""Output checks on the winning draft (deterministic code, no LLM).

Every cited chunk ID must be one the run retrieved; every number and paper ID in a
claim must appear in a cited chunk; a claim that fails is dropped. A claim that rests
on one source item gets cautious wording; a claim from an announcement names the
company, and one from news names the outlet. A claim of a new best result that rests
on one pre-print is flagged for the user.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..schemas import Claim

# A number may end a sentence ("reaches 62.3."), so the lookahead only rejects a following word character
# or a decimal point that continues the number.
NUMBER = re.compile(r"(?<![\w.])[-+]?\$?\d+(?:[.,]\d+)*(?:\s?(?:%|x|×|k|K|M|B|bn|ms|s))?(?!\w|[.,]\d)")
PAPER_ID = re.compile(r"\b(\d{4}\.\d{4,5})(?:v\d+)?\b")
NEW_BEST = re.compile(r"state[- ]of[- ]the[- ]art|\bSOTA\b|new best|best[- ]ever|new record|outperforms? all|"
                      r"tops the|first place|ranks? first|now first|#1\b|number one|leads? the leaderboard", re.I)
HEDGES = re.compile(r"\b(reports?|reported|claims?|claimed|says?|said|according to|suggests?|announced?|"
                    r"describes?|states?|finds?|found|shows?|introduces?|proposes?|presents?|lists?)\b", re.I)
YEARS = re.compile(r"^(19|20)\d{2}$")


def numbers_in(text: str) -> list[str]:
    """Numbers stated in a claim. Paper IDs are checked separately (PAPER_ID), so they are removed first."""
    text = PAPER_ID.sub(" ", text)
    out = []
    for m in NUMBER.finditer(text):
        tok = m.group(0).strip()
        core = re.sub(r"[^\d.,]", "", tok).strip(".,")
        if not core or (len(core) == 1 and tok.strip() == core):
            continue  # a bare single digit ("3 themes") is a count; "3x" or "5%" is a result
        out.append(core)
    return out


def _norm_num(s: str) -> str:
    s = s.replace(",", "")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def number_supported(num: str, texts: list[str]) -> bool:
    target = _norm_num(num)
    for t in texts:
        for m in NUMBER.finditer(t):
            if _norm_num(re.sub(r"[^\d.,]", "", m.group(0)).strip(".,")) == target:
                return True
    return False


@dataclass
class CheckReport:
    claims: list[Claim] = field(default_factory=list)
    dropped: list[Claim] = field(default_factory=list)
    reworded: list[Claim] = field(default_factory=list)
    flagged_new_best: list[Claim] = field(default_factory=list)
    invalid_citations: int = 0
    total_citations: int = 0


def cautious(text: str, chunks: list[dict[str, Any]]) -> str:
    """Name the company, outlet or leaderboard, or add cautious wording to a one-source claim."""
    meta = chunks[0]["meta"] if chunks else {}
    publisher = chunks[0].get("publisher") if chunks else ""
    st = meta.get("source_type")
    if HEDGES.search(text):
        return text
    lower = text[0].lower() + text[1:] if text else text
    if st == "announcement" and publisher:
        return f"{publisher} says {lower}"
    if st == "news" and publisher:
        return f"{publisher} reports {lower}"
    if st == "leaderboard":
        return f"According to {meta.get('title', 'the leaderboard')}, {lower}"
    if st == "paper":
        return f"One paper reports that {lower}"
    return f"According to one source, {lower}"


def check_claim(text: str, chunk_ids: list[str], chunks: dict[str, dict[str, Any]],
                theme_id: str | None, report: CheckReport) -> Claim:
    report.total_citations += len(chunk_ids)
    valid = [c for c in chunk_ids if c in chunks]
    report.invalid_citations += len(chunk_ids) - len(valid)
    claim = Claim(text=text, chunk_ids=valid, theme_id=theme_id)
    cited = [chunks[c] for c in valid]
    texts = [c["text"] + " " + c["meta"].get("title", "") for c in cited]
    claim.numbers = numbers_in(text)
    if not valid:
        claim.check_result, claim.check_note = "dropped", "cites no retrieved chunk"
    else:
        missing = [n for n in claim.numbers if not YEARS.match(n) and not number_supported(n, texts)]
        bad_ids = [p for p in PAPER_ID.findall(text) if not any(p in t or p in c["chunk_id"]
                                                                 for t, c in zip(texts, cited))]
        if missing:
            claim.check_result, claim.check_note = "dropped", f"number not in cited chunk: {', '.join(missing[:3])}"
        elif bad_ids:
            claim.check_result, claim.check_note = "dropped", f"paper ID not in cited chunk: {', '.join(bad_ids[:3])}"
        else:
            claim.check_result = "passed"
    if claim.check_result == "dropped":
        report.dropped.append(claim)
        return claim
    items = {c["meta"]["item_id"] for c in cited}
    claim.single_source = len(items) == 1
    if NEW_BEST.search(text) and claim.single_source and cited[0]["meta"].get("source_type") == "paper":
        claim.new_best_claim = True
        report.flagged_new_best.append(claim)
    if claim.single_source or cited[0]["meta"].get("source_type") in ("announcement", "news"):
        new_text = cautious(text, cited)
        if new_text != text:
            claim.text, claim.check_result = new_text, "reworded"
            claim.check_note = "cautious wording for a one-source claim"
            report.reworded.append(claim)
    report.claims.append(claim)
    return claim


def check_draft(draft: dict[str, Any], chunks: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], CheckReport]:
    """Check every claim in the draft. Returns the checked draft and a report."""
    report = CheckReport()
    summary = [check_claim(c["text"], c.get("chunk_ids", []), chunks, None, report)
               for c in draft.get("executive_summary", [])]
    bullets = [check_claim(b["text"], b.get("chunk_ids", []), chunks, b.get("theme_id"), report)
               for b in draft.get("bullets", [])]
    checked = dict(draft)
    checked["executive_summary"] = [c for c in summary if c.check_result != "dropped"]
    checked["bullets"] = [c for c in bullets if c.check_result != "dropped"]
    tech = []
    for t in draft.get("technology_map", []):
        ids = [c for c in t.get("chunk_ids", []) if c in chunks]
        if ids:
            tech.append({**t, "chunk_ids": ids})
    checked["technology_map"] = tech
    return checked, report
