"""Runs page: Running now shows only active runs; a past run's report and diagram open under its row."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from horizonscan.schemas import Run, TraceRecord
from horizonscan.storage import get_storage
from horizonscan.web.pages import runs as page


def _finished(st) -> Run:
    t0 = datetime.now(timezone.utc) - timedelta(minutes=10)
    run = Run(profile_id="p", status="delivered", stage="done", started_at=t0, ended_at=t0 + timedelta(minutes=5))
    st.put(run)
    for i, s in enumerate(["check", "learn", "harvest"]):
        st.put(TraceRecord(run_id=run.run_id, step="stage", agent="orchestrator", detail=s,
                           created_at=t0 + timedelta(seconds=i)))
    return run


def test_no_active_run_shows_no_diagram():
    _finished(get_storage())
    live = str(page.live_view())
    assert "flow-node" not in live and "No run is running" in live and "visualize" in live


def test_an_active_run_still_shows_its_diagram():
    st = get_storage()
    _finished(st)
    st.put(Run(profile_id="q", status="running", stage="check", started_at=datetime.now(timezone.utc)))
    assert "flow-node" in str(page.live_view())


def test_past_run_rows_have_report_and_visualize_links_and_no_new_window():
    run = _finished(get_storage())
    table = str(page.history_view())
    assert "'what': 'report'" in table and "'what': 'viz'" in table and run.run_id in table
    assert "_blank" not in table and "flow-node" not in table and "Iframe" not in table


def test_visualize_and_report_open_under_the_row():
    run = _finished(get_storage())
    viz = str(page.history_view({run.run_id: "viz"}))
    assert "flow-node" in viz and "run-panel-row" in viz and "run-close" in viz
    rep = str(page.history_view({run.run_id: "report"}))
    assert f"/report/{run.run_id}" in rep and "Iframe" in rep and "flow-node" not in rep


def test_toggle_opens_switches_and_closes():
    t = page.toggle_open
    assert t({}, {"type": "run-open", "run": "r1", "what": "viz"}, None) is None  # redrawn link, not a click
    opened = t({}, {"type": "run-open", "run": "r1", "what": "viz"}, 1)
    assert opened == {"r1": "viz"}
    assert t(opened, {"type": "run-open", "run": "r1", "what": "report"}, 1) == {"r1": "report"}
    assert t(opened, {"type": "run-open", "run": "r1", "what": "viz"}, 2) == {}  # same link again closes
    assert t({"r1": "viz", "r2": "report"}, {"type": "run-close", "run": "r2"}, 1) == {"r1": "viz"}


def test_history_key_changes_only_when_the_table_would():
    st = get_storage()
    run = _finished(st)
    k = page.history_key()
    assert page.history_key() == k
    run.status = "failed"
    st.put(run)
    assert page.history_key() != k


def test_rows_and_panels_have_stable_keys():
    run = _finished(get_storage())
    table = page.history_view({run.run_id: "report"})
    rows = table.children[1].children
    assert [r.key for r in rows] == [run.run_id, f"{run.run_id}-panel"]


def test_resume_and_open_record_the_table_they_drew():
    """Both redraw Past runs, so both return the new history key; the next poll then leaves an open report alone."""
    import dash

    app = dash.Dash(__name__)
    page.register(app)
    outs = app.callback_map
    resume_out = next(k for k in outs if "runs-msg.children" in k)
    open_out = next(k for k in outs if k.startswith("..runs-open.data"))
    assert "runs-history-key.data" in resume_out and "runs-history-key.data" in open_out


def test_history_key_is_read_before_the_table(monkeypatch):
    """A run that changes while the table is drawn must leave the key older than the table, never newer."""
    order = []
    monkeypatch.setattr(page, "history_key", lambda: order.append("key") or "k")
    monkeypatch.setattr(page, "history_view", lambda open_=None: order.append("view") or "table")
    monkeypatch.setattr(page, "live_view", lambda: "live")

    class R:
        run_id = "new"
    monkeypatch.setattr("horizonscan.runner.resume_run", lambda run_id: R())
    out = page.resume_clicked({"type": "resume-run", "run": "old", "at": "table"}, 1)
    assert out[2:] == ("table", "k") and order == ["key", "view"]
