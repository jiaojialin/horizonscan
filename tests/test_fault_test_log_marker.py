"""Alerts raised inside an eval fault test are logged as expected (INFO), not as real alerts (WARNING)."""
import logging

from horizonscan.observability.alerts import FAULT_TEST, alert, alerts_for
from horizonscan.storage import Storage


def test_real_alert_logs_warning(tmp_path, caplog):
    storage = Storage(tmp_path / "db.sqlite")
    with caplog.at_level(logging.INFO, logger="horizonscan"):
        alert("r1", "source_failure", "github failed: HTTP 503", storage)
    rec = [r for r in caplog.records if "alert source_failure" in r.getMessage()]
    assert rec and rec[0].levelno == logging.WARNING
    assert "fault test" not in rec[0].getMessage()


def test_fault_test_alert_is_marked_and_still_stored(tmp_path, caplog):
    storage = Storage(tmp_path / "db.sqlite")
    token = FAULT_TEST.set("source_failure")
    try:
        with caplog.at_level(logging.INFO, logger="horizonscan"):
            alert("r1", "source_failure", "github failed: HTTP 503 (injected fault)", storage)
    finally:
        FAULT_TEST.reset(token)
    rec = [r for r in caplog.records if "alert source_failure" in r.getMessage()]
    assert rec and rec[0].levelno == logging.INFO
    assert rec[0].getMessage().startswith("[fault test source_failure, expected]")
    assert [a.kind for a in alerts_for("r1", storage)] == ["source_failure"]
