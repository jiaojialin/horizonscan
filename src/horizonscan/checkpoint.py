"""Saved harvest results per run, so a failed run can be resumed without searching the same sources again.

During the harvest, each source's items are saved as soon as that source returns. Resuming a failed run
starts a new run that copies the failed run's search window and checkpoint: a source whose saved result
matches the current plan (same terms, qualifiers and feeds) is read from the checkpoint, and only the
sources that failed, were skipped, never ran or whose plan changed are searched again. Items the failed run
already parsed, embedded and stored are reused as they are, so nothing is embedded twice either.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

from .schemas import KV, Item, Run, SearchPlan
from .storage import Storage, get_storage

HOPS = "citation_hops"  # the one harvest step that is not a source; saved like one
FINISHED = ("delivered", "held_for_review", "fallback", "no_new_findings")  # a run that counted


def _key(run_id: str) -> str:
    return f"checkpoint:{run_id}"


def signature(plan: SearchPlan | None, source: str) -> str:
    from .dry_run import query_signature

    return query_signature(plan, source) if plan else ""


class Checkpoint:
    """One run's saved harvest. Writes go straight to storage, so they survive the run's process dying."""

    def __init__(self, run_id: str, storage: Storage | None = None, data: dict[str, Any] | None = None):
        self.run_id = run_id
        self.storage = storage or get_storage()
        self.data = data if data is not None else (self.storage.kv_get(_key(run_id)) or {})
        self.data.setdefault("sources", {})
        self.data.setdefault("released", [])
        self.data.setdefault("origin", {})  # source -> run that first harvested it
        self._lock = threading.Lock()

    # ------------------------------------------------------------ reading

    def items_for(self, source: str, plan: SearchPlan | None,
                  sig: str | None = None) -> tuple[list[Item], bool, str] | None:
        """Saved items for a source, if the source's search has not changed since; else None.

        sig overrides the plan's signature (citation hops depend on the seed papers, not on the plan)."""
        saved = self.data["sources"].get(source)
        if not saved or saved.get("sig") != (sig if sig is not None else signature(plan, source)):
            return None
        items = [Item.model_validate(x) for x in saved["items"]]
        return items, bool(saved.get("expanded")), self.data["origin"].get(source, self.run_id)

    @property
    def released(self) -> list[str]:
        return list(self.data["released"])

    # ------------------------------------------------------------ writing

    def save_source(self, source: str, plan: SearchPlan | None, items: list[Item], expanded: bool = False,
                    origin: str | None = None, sig: str | None = None) -> None:
        entry = {"sig": sig if sig is not None else signature(plan, source), "expanded": expanded,
                 "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "items": [i.model_dump(mode="json") for i in items]}
        with self._lock:
            self.data["sources"][source] = entry
            self.data["origin"][source] = origin or self.run_id
            self._write()

    def save_released(self, item_ids: list[str]) -> None:
        with self._lock:
            self.data["released"] = sorted(set(self.data["released"]) | set(item_ids))
            self._write()

    def _write(self) -> None:
        self.storage.kv_set(_key(self.run_id), self.data)


def load(run_id: str, storage: Storage | None = None) -> Checkpoint:
    return Checkpoint(run_id, storage)


def start_from(old_run_id: str, new_run_id: str, storage: Storage | None = None) -> Checkpoint:
    """The new run's checkpoint begins as a copy of the failed run's."""
    storage = storage or get_storage()
    old = storage.kv_get(_key(old_run_id)) or {}
    data = {"sources": dict(old.get("sources", {})), "released": list(old.get("released", [])),
            "origin": {s: old.get("origin", {}).get(s, old_run_id) for s in old.get("sources", {})},
            "resumed_from": old_run_id}
    cp = Checkpoint(new_run_id, storage, data)
    cp._write()
    return cp


def lineage(run: Run, storage: Storage | None = None) -> list[str]:
    """This run and every run it resumed, newest first."""
    storage = storage or get_storage()
    out, seen, cur = [], set(), run
    while cur is not None and cur.run_id not in seen:
        out.append(cur.run_id)
        seen.add(cur.run_id)
        cur = storage.get(Run, cur.resumed_from) if cur.resumed_from else None
    return out


def seeds_signature(papers: list[Item]) -> str:
    """Citation hops depend only on which papers they start from."""
    import hashlib

    return "seeds:" + hashlib.sha1(",".join(sorted(p.item_id for p in papers)).encode()).hexdigest()[:16]


def discard(run: Run, storage: Storage | None = None) -> None:
    """A run that finished (not failed) needs no checkpoint, and neither do the runs it resumed or any older
    failed run of the profile (a newer run counted, so those can no longer be resumed)."""
    storage = storage or get_storage()
    older = [r.run_id for r in storage.find(Run, profile_id=run.profile_id)
             if r.status == "failed" and r.started_at <= run.started_at]
    for rid in set(lineage(run, storage)) | set(older):
        storage.delete(KV, _key(rid))


def superseded(run: Run, storage: Storage | None = None) -> bool:
    """A newer run of the profile finished. Resuming this one would search an older window again."""
    storage = storage or get_storage()
    return any(r.status in FINISHED and r.started_at > run.started_at
               for r in storage.find(Run, profile_id=run.profile_id))


def resumed_by(run_id: str, storage: Storage | None = None) -> Run | None:
    """The run that resumed this one, if any."""
    storage = storage or get_storage()
    later = [r for r in storage.find(Run, profile_id=run.profile_id) if r.resumed_from == run_id] \
        if (run := storage.get(Run, run_id)) else []
    return max(later, key=lambda r: r.started_at) if later else None


def can_resume(run: Run, storage: Storage | None = None) -> bool:
    """Only a failed run that nobody has resumed yet, with no newer run of the profile finished since."""
    return run.status == "failed" and resumed_by(run.run_id, storage) is None and not superseded(run, storage)


def why_not(run: Run | None, storage: Storage | None = None, run_id: str = "") -> str | None:
    """Why a run cannot be resumed, in plain words; None when it can."""
    if run is None:
        return f"There is no run {run_id}."
    if run.status != "failed":
        return f"Run {run.run_id} {run.status.replace('_', ' ')}; only a failed run can be resumed."
    later = resumed_by(run.run_id, storage)
    if later is not None:
        return f"Run {run.run_id} was already resumed by run {later.run_id}."
    if superseded(run, storage):
        return (f"A newer run of {run.profile_id} has finished since run {run.run_id} failed, so its dates are "
                "already covered. Start a new run instead.")
    return None
