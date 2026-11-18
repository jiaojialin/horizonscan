"""Runs page: the run as a diagram of its stages, built from the run's traces."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from helpers import approve, clients, make_profile

from horizonscan.ingestion.worker import Worker
from horizonscan.observability.trace import trace
from horizonscan.pipeline import Pipeline
from horizonscan.schemas import Run, TraceRecord
from horizonscan.storage import get_storage
from horizonscan.synthesis.mcp_server import LocalBranches
from horizonscan.web.pages.runs import FLOW, NODES, flow_view, live_view, stage_timeline


@pytest.fixture
def no_parse(monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)


def _run(p, cfg):
    cfg["retrieval"]["relevance_gate"] = 0.05
    return Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                    notify=False).run(p)


def test_a_delivered_run_shows_every_stage_done_with_calls(fake_llm, no_parse, cfg, keys):
    p = make_profile()
    approve(p)
    run = _run(p, cfg)
    nodes = {n["stage"]: n for n in stage_timeline(run)}
    assert run.status in ("delivered", "held_for_review")
    assert all(n["state"] == "done" for n in nodes.values())
    assert nodes["synthesize"]["llm_calls"] > 0 and nodes["synthesize"]["kind"] == "Agents"
    assert nodes["retrieve"]["kind"] == "Agent" and "Retrieval Planner" in nodes["retrieve"]["who"]
    assert nodes["check"]["llm_calls"] == 0 and nodes["check"]["kind"] == "Code"
    assert sum(n["llm_calls"] for n in nodes.values()) <= run.llm_calls + 1
    page = str(flow_view(run))
    assert "Claude Opus 5.5" in page and "Hover a box for what it does" in page
    assert NODES["harvest"][2][:40] in page  # the tooltip text


def test_a_run_that_found_nothing_new_shows_where_it_ended(fake_llm, no_parse, cfg, keys, monkeypatch):
    from horizonscan import pipeline as pl

    p = make_profile()
    approve(p)
    monkeypatch.setattr(pl, "cluster", lambda *a, **k: [])
    run = _run(p, cfg)
    states = {n["stage"]: n["state"] for n in stage_timeline(run)}
    assert run.status == "no_new_findings"
    assert states["harvest"] == "done" and states["cluster"] == "stopped"
    assert states["retrieve"] == states["synthesize"] == "skipped"


def test_a_failed_run_marks_the_failing_stage(keys):
    p = make_profile()  # no approved plan: the check stage stops the run
    run = Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                   notify=False).run(p)
    nodes = {n["stage"]: n for n in stage_timeline(run)}
    assert run.status == "failed" and nodes["check"]["state"] == "failed" and nodes["check"]["note"]
    assert nodes["learn"]["state"] == "skipped"


def test_a_running_run_shows_done_current_and_waiting():
    st = get_storage()
    t0 = datetime.now(timezone.utc) - timedelta(minutes=5)
    run = Run(profile_id="p", status="running", stage="retrieve", started_at=t0)
    st.put(run)
    for i, stage in enumerate(["check", "learn", "harvest", "cluster", "retrieve"]):
        st.put(TraceRecord(run_id=run.run_id, step="stage", agent="orchestrator", detail=stage,
                           created_at=t0 + timedelta(seconds=30 * i)))
    st.put(TraceRecord(run_id=run.run_id, step="cluster_label", agent="labeler", model="claude-haiku-5-5",
                       tokens_in=100, tokens_out=20, created_at=t0 + timedelta(seconds=100)))
    nodes = {n["stage"]: n for n in stage_timeline(run)}
    assert [nodes[s]["state"] for s in FLOW] == ["done"] * 4 + ["current"] + ["waiting"] * 3
    assert nodes["cluster"]["llm_calls"] == 1 and nodes["cluster"]["tokens"] == 120 and nodes["harvest"]["seconds"] == 30
    page = str(live_view())
    assert "running now" in page and "so far" in page
    assert trace  # imported for completeness of the trace API


def test_durations_show_decimals_under_a_second_and_whole_seconds_above():
    from horizonscan.web.pages.runs import _dur

    assert _dur(0.0213) == "0.02s" and _dur(0.001) == "<0.01s" and _dur(0.996) == "1.00s"
    assert _dur(1.7) == "1s" and _dur(59.9) == "59s" and _dur(125) == "2m 05s" and _dur(None) == ""


def test_the_running_stage_and_run_count_up_in_the_browser():
    from horizonscan.web.pages import runs as runs_page

    st = get_storage()
    t0 = datetime.now(timezone.utc) - timedelta(seconds=75)
    run = Run(profile_id="p", status="running", stage="harvest", started_at=t0)
    st.put(run)
    for i, s in enumerate(["check", "learn", "harvest"]):
        st.put(TraceRecord(run_id=run.run_id, step="stage", agent="orchestrator", detail=s,
                           created_at=t0 + timedelta(seconds=0.02 * i)))
    page = str(live_view())
    assert page.count("live-secs") == 2  # the running stage, and the run's total in the card head
    assert "0.02s" in page  # check and learn: short stages keep their decimals
    assert "running for" in page and "1m 1" in page
    assert "padStart" in runs_page.TICK_JS
