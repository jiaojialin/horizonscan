"""What a running run is doing right now, for the live line in each box on the Runs page.

Each stage writes a short line ("Searching github (3 of 6)", "Critic scoring outline 2 of 3") and, for the
harvest, one entry per source with its state. It is one small row in the KV table per run, replaced on every
update and deleted when the run ends; the history stays in the traces. Writing it never fails a run.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any

from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan.activity")

# Per-source states in the harvest list.
WAITING, RUNNING, DONE, FAILED, SKIPPED, REUSED = "waiting", "running", "done", "failed", "skipped", "reused"


def _key(run_id: str) -> str:
    return f"activity:{run_id}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Activity:
    """The live state of one stage of one run."""

    def __init__(self, run_id: str | None, stage: str, storage: Storage | None = None):
        self.run_id = run_id
        self.stage = stage
        self.storage = storage
        self.data: dict[str, Any] = {"stage": stage, "line": "", "since": _now(), "items": {}}
        self._lock = threading.RLock()  # the harvest updates it from several threads

    def line(self, text: str, keep_timer: bool = False) -> None:
        """What the stage is doing now; its timer restarts unless keep_timer."""
        with self._lock:
            if text != self.data["line"] or not keep_timer:
                self.data["line"] = text
                if not keep_timer:
                    self.data["since"] = _now()
            self._write()

    def item(self, name: str, state: str, note: str = "") -> None:
        """One entry of a list, such as a source in the harvest."""
        with self._lock:
            entry = self.data["items"].setdefault(name, {})
            if state == RUNNING and entry.get("state") != RUNNING:
                entry["since"] = _now()
            entry.update(state=state, note=note)
            self._write()

    def items(self, names: list[str]) -> None:
        """Start a list with every entry waiting."""
        with self._lock:
            self.data["items"] = {n: {"state": WAITING, "note": ""} for n in names}
            self._write()

    def progress(self, total: int) -> None:
        """'Searching a, b (k of N sources done)', counted and written under one lock so threads never mix counts."""
        with self._lock:
            states = [e.get("state") for e in self.data["items"].values()]
            running = self.in_state(RUNNING)
            done = total - states.count(WAITING) - len(running)
            if running:
                self.line(f"Searching {', '.join(running)} ({done} of {total} sources done)", keep_timer=True)

    def in_state(self, state: str) -> list[str]:
        with self._lock:
            return [n for n, e in self.data["items"].items() if e.get("state") == state]

    def _write(self) -> None:
        if not self.run_id:
            return
        try:
            with self._lock:
                (self.storage or get_storage()).kv_set(_key(self.run_id), self.data)
        except Exception as exc:  # noqa: BLE001 - progress display must never break a run
            log.debug("activity write failed: %s", exc)


def start(run_id: str | None, stage: str, storage: Storage | None = None, line: str = "") -> Activity:
    act = Activity(run_id, stage, storage)
    if line:
        act.line(line)
    else:
        act._write()
    return act


def current(run_id: str, storage: Storage | None = None) -> dict[str, Any] | None:
    try:
        return (storage or get_storage()).kv_get(_key(run_id))
    except Exception:  # noqa: BLE001
        return None


def clear(run_id: str, storage: Storage | None = None) -> None:
    from ..schemas import KV

    try:
        (storage or get_storage()).delete(KV, _key(run_id))
    except Exception:  # noqa: BLE001
        pass


def seconds_since(iso: str | None) -> float:
    if not iso:
        return 0.0
    try:
        return max(0.0, (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds())
    except ValueError:
        return 0.0
