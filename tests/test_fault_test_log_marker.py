"""Log lines made during an eval fault test are marked, so planted errors don't read as real problems."""
import contextvars
import logging
from concurrent.futures import ThreadPoolExecutor

from horizonscan.observability.alerts import FAULT_TEST, alert, alerts_for, fault_test_logging
from horizonscan.storage import Storage


def _lines(caplog, text):
    return [r for r in caplog.records if text in r.getMessage()]


def test_real_alert_logs_warning(tmp_path, caplog):
    storage = Storage(tmp_path / "db.sqlite")
    with fault_test_logging(), caplog.at_level(logging.INFO):
        alert("r1", "source_failure", "github failed: HTTP 503", storage)
    rec = _lines(caplog, "alert source_failure")
    assert rec and rec[0].levelno == logging.WARNING
    assert "fault test" not in rec[0].getMessage() and "expected" not in rec[0].getMessage()


def test_fault_test_alert_is_marked_and_still_stored(tmp_path, caplog):
    storage = Storage(tmp_path / "db.sqlite")
    token = FAULT_TEST.set("source_failure")
    try:
        with fault_test_logging(), caplog.at_level(logging.INFO):
            alert("r1", "source_failure", "github failed: HTTP 503 (injected fault)", storage)
    finally:
        FAULT_TEST.reset(token)
    rec = _lines(caplog, "alert source_failure")
    assert rec and rec[0].levelno == logging.INFO
    assert rec[0].getMessage() == ("[fault test source_failure] alert source_failure (expected): "
                                   "github failed: HTTP 503 (injected fault)")
    assert [a.kind for a in alerts_for("r1", storage)] == ["source_failure"]


def test_library_lines_and_copied_threads_are_marked(caplog):
    lib = logging.getLogger("crewai.flow.runtime")
    token = FAULT_TEST.set("budget_hit")
    try:
        with fault_test_logging(), caplog.at_level(logging.INFO):
            lib.error("Error executing listener %s: %s", "call_llm_and_parse", "LLM call budget hit")
            with ThreadPoolExecutor(1) as pool:
                pool.submit(contextvars.copy_context().run, lib.error, "from a worker thread").result()
    finally:
        FAULT_TEST.reset(token)
    assert _lines(caplog, "Error executing")[0].getMessage() == (
        "[fault test budget_hit] Error executing listener call_llm_and_parse: LLM call budget hit")
    assert _lines(caplog, "worker thread")[0].getMessage().startswith("[fault test budget_hit] ")
    assert _lines(caplog, "Error executing")[0].levelno == logging.ERROR  # only alerts are downgraded


def test_factory_is_restored_and_lines_after_are_plain(caplog):
    before = logging.getLogRecordFactory()
    with fault_test_logging():
        pass
    assert logging.getLogRecordFactory() is before
    with caplog.at_level(logging.INFO):
        logging.getLogger("horizonscan").info("after the tests")
    assert _lines(caplog, "after the tests")[0].getMessage() == "after the tests"
