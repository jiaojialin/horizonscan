"""Human-review triggers (plan section 8, "Human intervention").

Routine digests go out without review. A case goes to the user only when a trigger fires.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..config import get_config
from ..guardrails.output_checks import CheckReport
from ..schemas import Branch, ReviewCase, Run


@dataclass
class Routing:
    hold_digest: bool = False
    reasons: list[str] = field(default_factory=list)
    cases: list[ReviewCase] = field(default_factory=list)


def _norm(t: str) -> str:
    return " ".join(t.lower().split())[:80]


def evaluate(run: Run, best: Branch | None, report: CheckReport | None, draft_claims: list[dict] | None = None) -> Routing:
    """Near-threshold score, Critic/code disagreement and one-source best-result claims."""
    r = Routing()
    if best is None or report is None:
        return r
    threshold = float(get_config().tot["critic_threshold"])
    margin = float(get_config().review["near_threshold_margin"])
    if best.total_score is not None and best.total_score - threshold <= margin:
        r.hold_digest = True
        r.reasons.append("near_threshold")
        r.cases.append(ReviewCase(run_id=run.run_id, profile_id=run.profile_id, trigger="near_threshold",
                                  target_id=best.node_id,
                                  summary=f"Best branch scored {best.total_score:.2f}, within {margin} of the "
                                          f"Critic threshold {threshold}.",
                                  context={"score": best.total_score, "scores": best.scores}))
    verdicts = (best.content.get("_critic") or {}).get("verdicts", [])
    supported = {_norm(v["claim"]) for v in verdicts if v.get("verdict") == "supported"}
    disagree = [c for c in report.dropped
                if any(_norm(c.text).startswith(s[:40]) or s.startswith(_norm(c.text)[:40]) for s in supported)]
    if disagree:
        r.hold_digest = True
        r.reasons.append("critic_code_disagree")
        r.cases.append(ReviewCase(run_id=run.run_id, profile_id=run.profile_id, trigger="critic_code_disagree",
                                  target_id=best.node_id,
                                  summary=f"The Critic marked {len(disagree)} claim(s) supported that the code check dropped.",
                                  context={"claims": [{"text": c.text, "note": c.check_note, "chunk_ids": c.chunk_ids}
                                                      for c in disagree],
                                           "score": best.total_score}))
    for claim in report.flagged_new_best:
        r.cases.append(ReviewCase(run_id=run.run_id, profile_id=run.profile_id, trigger="single_source_best",
                                  target_id=claim.claim_id,
                                  summary="A claim of a new best result rests on one pre-print.",
                                  context={"text": claim.text, "chunk_ids": claim.chunk_ids,
                                           "score": best.total_score}))
    return r
