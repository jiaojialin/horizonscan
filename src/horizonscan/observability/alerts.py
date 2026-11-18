"""Alerts: short notices about a problem. They go in the run report and the email."""
from __future__ import annotations

import logging

from ..config import redact
from ..schemas import Alert, AlertKind
from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan")


def alert(run_id: str | None, kind: AlertKind, message: str, storage: Storage | None = None) -> Alert:
    rec = Alert(run_id=run_id, kind=kind, message=redact(message)[:1000])
    (storage or get_storage()).put(rec)
    log.warning("alert %s: %s", kind, rec.message)
    return rec


def alerts_for(run_id: str, storage: Storage | None = None) -> list[Alert]:
    return (storage or get_storage()).find(Alert, run_id=run_id, order_by="created_at")
