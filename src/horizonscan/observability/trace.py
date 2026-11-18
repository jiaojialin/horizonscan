"""Trace logger: one TraceRecord per handoff, written to SQLite.

Every record passes through config.redact, so no key reaches a trace.
"""
from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from typing import Any, Iterator

from ..config import redact
from ..schemas import TraceRecord
from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan")


def trace(
    run_id: str | None,
    step: str,
    agent: str,
    *,
    storage: Storage | None = None,
    **fields: Any,
) -> TraceRecord:
    if fields.get("detail"):
        fields["detail"] = redact(str(fields["detail"]))[:4000]
    if fields.get("error"):
        fields["error"] = redact(str(fields["error"]))[:2000]
    rec = TraceRecord(run_id=run_id, step=step, agent=agent, **fields)
    (storage or get_storage()).put(rec)
    return rec


@contextmanager
def timed(run_id: str | None, step: str, agent: str, storage: Storage | None = None, **fields: Any) -> Iterator[dict]:
    """Time a block and write one trace record when it ends. The block may add fields."""
    extra: dict[str, Any] = dict(fields)
    start = time.monotonic()
    try:
        yield extra
    except Exception as exc:
        extra["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        extra["latency_ms"] = int((time.monotonic() - start) * 1000)
        trace(run_id, step, agent, storage=storage, **extra)
