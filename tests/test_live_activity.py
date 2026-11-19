"""The live line in each box of the Runs diagram: what the stage is doing now, and the harvest's sources."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from helpers import approve, clients, make_profile

from horizonscan.ingestion.worker import Worker
from horizonscan.observability import activity
from horizonscan.observability.trace import trace
from horizonscan.pipeline import Pipeline
from horizonscan.schemas import KV, Run, TraceRecord
from horizonscan.storage import get_storage
from horizonscan.synthesis.mcp_server import LocalBranches
from horizonscan.web.pages.runs import flow_view


@pytest.fixture
def no_parse(monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)


@pytest.fixture
def lines(monkeypatch):
    """Every live line and source state a run writes, in order."""
    seen: list[str] = []
    real = activity.Activity._write

    def record(self):
        seen.append(f"{self.stage}: {self.data['line']}")
        for name, e in self.data["items"].items():
            seen.append(f"{self.stage}/{name}: {e['state']}")
        real(self)
    monkeypatch.setattr(activity.Activity, "_write", record)
    return seen


def _pipe(cl):
    return Pipeline(worker=Worker(clients=cl, use_docling=False), branches_factory=LocalBranches, notify=False)


def test_each_stage_says_what_it_is_doing(fake_llm, no_parse, cfg, keys, lines):
    cfg["retrieval"]["relevance_gate"] = 0.05
    p = make_profile()
    approve(p)
    run = _pipe(clients()).run(p)
    assert run.status in ("delivered", "held_for_review")
    text = "\n".join(lines)
    for expected in ["harvest: Searching ", "sources done)",
                     "harvest/github: running", "harvest/github: done", "harvest: Linking",
                     "harvest: Reading item 1 of", "harvest: Embedding", "cluster: Grouping",
                     "cluster: Naming theme 1 of", "retrieve: Theme 1 of",
                     "synthesize: Depth 1: Thought Generator writing 3 outlines",
                     "synthesize: Depth 1: Critic scoring outline 1 of 3", "synthesize: Depth 3: Thought Generator",
                     "check_output: Checking"]:
        assert expected in text, expected
    assert get_storage().get(KV, f"activity:{run.run_id}") is None  # cleared once the run is done


def test_a_failed_run_shows_where_it_stopped_and_each_source(fake_llm, no_parse, cfg, keys, monkeypatch):
    from horizonscan import pipeline as pl

    p = make_profile()
    approve(p)
    real = pl.cluster

    def boom(run, *a, **k):
        activity.start(run.run_id, "cluster", None, "Grouping 6 items into themes")
        raise RuntimeError("429 RESOURCE_EXHAUSTED")
    monkeypatch.setattr(pl, "cluster", boom)
    run = _pipe(clients(fail={"github"})).run(p)
    monkeypatch.setattr(pl, "cluster", real)
    assert run.status == "failed"
    page = str(flow_view(run))
    assert "Stopped while: " in page and "Grouping 6 items into themes" in page
    assert "flow-item failed" in page and "'github'" in page  # the failed source in the harvest box
    assert "flow-item done" in page and "flow-item-count" in page


def test_a_running_harvest_lists_sources_with_a_live_timer_on_the_one_being_searched():
    st = get_storage()
    t0 = datetime.now(timezone.utc) - timedelta(seconds=40)
    run = Run(profile_id="p", status="running", stage="harvest", started_at=t0)
    st.put(run)
    for i, s in enumerate(["check", "learn", "harvest"]):
        st.put(TraceRecord(run_id=run.run_id, step="stage", agent="orchestrator", detail=s,
                           created_at=t0 + timedelta(seconds=0.01 * i)))
    act = activity.start(run.run_id, "harvest", st)
    act.items(["arxiv", "github", "rss"])
    act.item("arxiv", activity.DONE, "40 items")
    act.item("github", activity.RUNNING)
    act.line("Searching github (2 of 3)")
    page = str(flow_view(run, st))
    assert "Now: " in page and "Searching github (2 of 3)" in page
    assert "flow-item running" in page and "flow-item waiting" in page and "40 items" in page  # count shown, note on hover
    assert page.count("live-secs") == 3  # the stage, its live line, and the source being searched


def test_progress_writes_never_break_a_run(monkeypatch):
    st = get_storage()
    monkeypatch.setattr(st, "kv_set", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")))
    act = activity.start("run_x", "harvest", st, "Searching arxiv")
    act.item("arxiv", activity.RUNNING)  # no exception
    trace("run_x", "harvest", "worker", detail="still fine")


def test_every_callback_output_is_in_a_page_layout(keys):
    """A rebase once dropped the Runs page's message area while its callback still wrote to it."""
    from horizonscan.web import app as webapp

    app = webapp.create_app(start_scheduler=False)
    ids: set[str] = set()

    def walk(node):
        if isinstance(node, (list, tuple)):
            for x in node:
                walk(x)
            return
        if not hasattr(node, "to_plotly_json"):
            return
        if isinstance(getattr(node, "id", None), str):
            ids.add(node.id)
        walk(getattr(node, "children", None))
    walk(app.layout)
    for _, _, mod in webapp.PAGES:
        walk(mod.layout(""))
    walk(webapp.welcome.layout(""))  # the first-run setup page (its Continue button shows once both keys are set)
    missing = []
    for cb in app._callback_list:
        for part in cb["output"].strip(".").split("..."):
            cid = part.rsplit(".", 1)[0]
            if not cid.startswith("{") and cid not in ids:
                missing.append(part)
    assert not missing, missing


def test_a_source_being_searched_when_the_run_failed_shows_stopped_not_a_timer():
    st = get_storage()
    t0 = datetime.now(timezone.utc) - timedelta(seconds=40)
    run = Run(profile_id="p", status="failed", stage="done", started_at=t0, ended_at=t0 + timedelta(seconds=30),
              error="RuntimeError: boom")
    st.put(run)
    for i, s in enumerate(["check", "learn", "harvest"]):
        st.put(TraceRecord(run_id=run.run_id, step="stage", agent="orchestrator", detail=s,
                           created_at=t0 + timedelta(seconds=0.01 * i)))
    act = activity.start(run.run_id, "harvest", st)
    act.items(["arxiv", "github"])
    act.item("arxiv", activity.DONE, "40 items")
    act.item("github", activity.RUNNING)
    act.line("Searching github (1 of 2 sources done)")
    page = str(flow_view(run, st))
    assert "flow-item stopped" in page and "Stopped while: " in page
    assert "live-secs" not in page  # nothing keeps ticking on a finished run


def test_reused_citation_hops_show_as_reused(monkeypatch, cfg, keys):
    from horizonscan import checkpoint as checkpoints
    from horizonscan.ingestion import worker as worker_mod
    from horizonscan.ingestion.sources import SemanticScholarClient
    from horizonscan.ingestion.worker import IngestResult, Worker
    from horizonscan.retrieval.search_plan import latest_plan
    from helpers import new_run

    from fakes import fixture_clients

    class OfflineS2(SemanticScholarClient):
        def __init__(self):
            self.name = "semantic_scholar"

        def harvest(self, ctx):
            return []

    calls = []
    monkeypatch.setattr(worker_mod, "citation_hops", lambda *a, **k: calls.append(1) or [])
    seen = []
    real = activity.Activity.item

    def record(self, name, state, note=""):
        seen.append((name, state))
        real(self, name, state, note)
    monkeypatch.setattr(activity.Activity, "item", record)

    p = make_profile(sources=["arxiv", "semantic_scholar"])
    approve(p)
    cl = {"arxiv": fixture_clients()["arxiv"], "semantic_scholar": OfflineS2()}
    run = new_run(p)
    get_storage().put(run)
    plan = latest_plan(p.id)
    w = Worker(clients=cl, use_docling=False, check_source_keys=False)
    cp = checkpoints.Checkpoint(run.run_id)
    w.harvest(p, plan, run, run.window_start, run.window_end, IngestResult(), cp)  # searches, saves hops
    assert calls == [1] and ("citation hops", "running") in seen

    seen.clear()
    w.harvest(p, plan, run, run.window_start, run.window_end, IngestResult(), cp)  # same seeds: reused
    assert calls == [1]
    hops = [s for n, s in seen if n == "citation hops"]
    assert hops == ["reused"]
