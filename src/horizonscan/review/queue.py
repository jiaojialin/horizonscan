"""Review queue: the user's decisions on held cases. SQLite stores every decision with the run ID."""
from __future__ import annotations

from datetime import datetime, timezone

from ..schemas import Chunk, Claim, Digest, ReviewCase, Run
from ..storage import Storage, get_storage

ACTIONS = {
    "near_threshold": ["approve", "edit", "reject"],
    "critic_code_disagree": ["approve", "edit", "reject"],
    "no_branch_passed": ["acknowledge"],
    "single_source_best": ["keep", "remove"],
    "held_back_chunk": ["approve", "drop"],
    "relevance_gate_failed": ["widen", "skip"],
    "plan_change": ["acknowledge"],
}


def open_cases(storage: Storage | None = None, profile_id: str | None = None) -> list[ReviewCase]:
    storage = storage or get_storage()
    cases = storage.find(ReviewCase, profile_id=profile_id) if profile_id else storage.all(ReviewCase)
    return sorted([c for c in cases if c.decision is None], key=lambda c: c.created_at, reverse=True)


def digest_for_run(run_id: str, storage: Storage) -> Digest | None:
    found = storage.find(Digest, run_id=run_id)
    return found[0] if found else None


def chunks_for(chunk_ids: list[str], storage: Storage) -> dict[str, dict]:
    """Chunk dicts as the output checker and renderer expect them, with the publisher from the item.

    Reads the vector store, and falls back to the SQLite chunk records when it is unavailable.
    """
    from ..retrieval.store import get_store
    from ..schemas import Item

    try:
        got = get_store().get(list(chunk_ids))
    except Exception:  # noqa: BLE001 - the SQLite fallback below covers it
        got = {}
    out: dict[str, dict] = {}
    for cid in chunk_ids:
        c = storage.get(Chunk, cid)
        if c is None and cid not in got:
            continue
        base = got.get(cid) or {"chunk_id": cid, "text": c.text,
                                "meta": {"item_id": c.item_id, "title": c.title, "source": c.source,
                                         "source_type": c.source_type, "section": c.section, "url": c.url}}
        item = storage.get(Item, base["meta"]["item_id"])
        out[cid] = {**base, "publisher": item.authors[0] if item and item.authors else ""}
    return out


def edit_claim(claim_id: str, new_text: str, storage: Storage | None = None) -> Claim:
    """An edited claim must still cite a chunk and pass the output check again."""
    from ..guardrails.output_checks import CheckReport, check_claim

    storage = storage or get_storage()
    claim = storage.get(Claim, claim_id)
    if claim is None:
        raise KeyError(claim_id)
    if not claim.chunk_ids:
        raise ValueError("the claim cites no chunk")
    chunks = chunks_for(claim.chunk_ids, storage)
    rep = CheckReport()
    checked = check_claim(new_text, claim.chunk_ids, chunks, claim.theme_id, rep)
    if checked.check_result == "dropped":
        raise ValueError(f"the edited claim fails the output check: {checked.check_note}")
    claim.text = checked.text
    claim.check_result = checked.check_result
    claim.check_note = "edited by the user"
    storage.put(claim)
    return claim


def ordered_claims(digest: Digest, storage: Storage) -> list[Claim]:
    found = {c.claim_id: c for c in storage.find(Claim, digest_id=digest.digest_id)}
    return [found[c] for c in digest.claim_ids if c in found]


def decide(case_id: str, decision: str, edit: str | None = None, storage: Storage | None = None,
           notify: bool = True) -> ReviewCase:
    storage = storage or get_storage()
    case = storage.get(ReviewCase, case_id)
    if case is None:
        raise KeyError(case_id)
    if decision not in ACTIONS.get(case.trigger, []):
        raise ValueError(f"'{decision}' is not an action for {case.trigger}")
    digest = digest_for_run(case.run_id, storage)
    run = storage.get(Run, case.run_id)

    if case.trigger in ("near_threshold", "critic_code_disagree") and digest:
        if decision in ("approve", "edit"):
            others = [c for c in open_cases(storage) if c.run_id == case.run_id and c.case_id != case.case_id
                      and c.trigger in ("near_threshold", "critic_code_disagree")]
            for other in others:  # one decision covers the held digest
                other.decision, other.decided_at = decision, datetime.now(timezone.utc)
                storage.put(other)
            digest.status = "delivered"
            if run:
                run.status = "delivered"
        else:
            digest.status = "rejected"
            if run:
                run.status = "failed" if run.status == "held_for_review" else run.status
    elif case.trigger == "single_source_best" and digest and decision == "remove":
        claim = storage.get(Claim, case.target_id)
        if claim:
            claim.check_result, claim.check_note = "dropped", "removed by the user"
            storage.put(claim)
            digest.claim_ids = [c for c in digest.claim_ids if c != claim.claim_id]
    elif case.trigger == "held_back_chunk" and decision == "approve":
        from ..ingestion.worker import Worker

        Worker().release_chunk(case.target_id, case.profile_id)
    elif case.trigger == "relevance_gate_failed" and run:
        run.status = "no_new_findings" if decision == "skip" else run.status

    case.decision, case.edit = decision, edit
    case.decided_at = datetime.now(timezone.utc)
    storage.put(case)
    if digest:
        # Edited summary claims change the summary that the email and the Summary page show.
        digest.summary = " ".join(c.text for c in ordered_claims(digest, storage) if c.theme_id is None)
        storage.put(digest)
        _rerender(digest, storage)
    if run:
        storage.put(run)
    if notify and digest and run and case.trigger in ("near_threshold", "critic_code_disagree") \
            and decision in ("approve", "edit"):
        from ..notify.email import send_for_run

        send_for_run(run.run_id, storage)
    return case


def _rerender(digest: Digest, storage: Storage) -> None:
    """Rewrite digest.md after a decision so the saved file matches the web app."""
    from ..digest.render import render_markdown
    from ..profiles import load_profile

    run = storage.get(Run, digest.run_id)
    try:
        profile = load_profile(digest.profile_id)
    except (FileNotFoundError, ValueError):
        return
    claims = ordered_claims(digest, storage)
    chunks = chunks_for(sorted({cid for c in claims for cid in c.chunk_ids}), storage)
    checked = {"themes": []} if claims else None
    md = render_markdown(digest, profile, run, claims, chunks, checked, storage)
    if digest.markdown_path:
        with open(digest.markdown_path, "w", encoding="utf-8") as fh:
            fh.write(md)
