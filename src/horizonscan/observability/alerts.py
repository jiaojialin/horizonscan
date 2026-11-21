"""Alerts: short notices about a problem. They go in the run report and the email."""
from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import ContextVar

from ..config import redact
from ..schemas import Alert, AlertKind
from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan")

# Set by the evaluation's fault tests to the test's name. While set, every log line (ours and libraries', such as
# CrewAI's) starts with "[fault test <name>]" (see fault_test_logging), and alerts, which the test plants on purpose,
# log at INFO as expected. The alert itself is stored the same way (the test checks it fired).
FAULT_TEST: ContextVar[str | None] = ContextVar("horizonscan_fault_test", default=None)


@contextmanager
def fault_test_logging():
    """Prefix log records made while FAULT_TEST is set, in this thread or any that copied its context."""
    previous = logging.getLogRecordFactory()

    def factory(*args, **kwargs) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        test = FAULT_TEST.get()
        if test:
            try:
                message = record.getMessage()
            except Exception:  # noqa: BLE001 - a badly formatted record is logged as it is
                return record
            record.msg, record.args = f"[fault test {test}] {message}", ()
        return record

    logging.setLogRecordFactory(factory)
    try:
        yield
    finally:
        logging.setLogRecordFactory(previous)


def alert(run_id: str | None, kind: AlertKind, message: str, storage: Storage | None = None) -> Alert:
    rec = Alert(run_id=run_id, kind=kind, message=redact(message)[:1000])
    (storage or get_storage()).put(rec)
    test = FAULT_TEST.get()
    if test:
        log.info("alert %s (expected): %s", kind, rec.message)  # the record factory adds the test name
    else:
        log.warning("alert %s: %s", kind, rec.message)
    return rec


def alerts_for(run_id: str, storage: Storage | None = None) -> list[Alert]:
    return (storage or get_storage()).find(Alert, run_id=run_id, order_by="created_at")
