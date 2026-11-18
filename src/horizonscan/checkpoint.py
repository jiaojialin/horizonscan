"""Saved harvest results per run, so a failed run can be resumed without searching the same sources again.

During the harvest, each source's items are saved as soon as that source returns. Resuming a failed run
starts a new run that copies the failed run's search window and checkpoint: a source whose saved result
matches the current plan (same terms, qualifiers and feeds) is read from the checkpoint, and only the
sources that failed, were skipped, never ran or whose plan changed are searched again. Items the failed run
already parsed, embedded and stored are reused as they are, so nothing is embedded twice either.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .schemas import KV, Item, Run, SearchPlan
from .storage import Storage, get_storage

HOPS = "citation_hops"  # the one harvest step that is not a source; saved like one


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

    # ------------------------------------------------------------ reading

    def items_for(self, source: str, plan: SearchPlan | None) -> tuple[list[Item], bool, str] | None:
        """Saved items for a source, if the source's search has not changed since; else None."""
        saved = self.data["sources"].get(source)
        if not saved or saved.get("sig") != signature(plan, source):
            return None
        items = [Item.model_validate(x) for x in saved["items"]]
        return items, bool(saved.get("expanded")), self.data["origin"].get(source, self.run_id)

    @property
    def released(self) -> list[str]:
        return list(self.data["released"])

    # ------------------------------------------------------------ writing

    def save_source(self, source: str, plan: SearchPlan | None, items: list[Item], expanded: bool = False,
                    origin: str | None = None) -> None:
        self.data["sources"][source] = {
            "sig": signature(plan, source), "expanded": expanded,
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "items": [i.model_dump(mode="json") for i in items]}
        self.data["origin"][source] = origin or self.run_id
        self._write()

    def save_released(self, item_ids: list[str]) -> None:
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


def discard(run: Run, storage: Storage | None = None) -> None:
    """A run that finished (not failed) needs no checkpoint, and neither do the runs it resumed."""
    storage = storage or get_storage()
    for rid in lineage(run, storage):
        storage.delete(KV, _key(rid))


def resumed_by(run_id: str, storage: Storage | None = None) -> Run | None:
    """The run that resumed this one, if any."""
    storage = storage or get_storage()
    later = [r for r in storage.find(Run, profile_id=run.profile_id) if r.resumed_from == run_id] \
        if (run := storage.get(Run, run_id)) else []
    return max(later, key=lambda r: r.started_at) if later else None


def can_resume(run: Run, storage: Storage | None = None) -> bool:
    """Only a failed run that nobody has resumed yet."""
    return run.status == "failed" and resumed_by(run.run_id, storage) is None
