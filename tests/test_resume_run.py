"""Resuming a failed run: sources it already searched are read from its saved harvest, not searched again."""
from __future__ import annotations

import pytest
from helpers import approve, clients, make_profile

from horizonscan import checkpoint as checkpoints
from horizonscan import runner
from horizonscan.ingestion.worker import Worker
from horizonscan.pipeline import Pipeline
from horizonscan.retrieval.search_plan import decide, edit_plan, latest_plan
from horizonscan.schemas import Item, KV, Run
from horizonscan.storage import get_storage
from horizonscan.synthesis.mcp_server import LocalBranches
from horizonscan.web.pages import runs as runs_page


@pytest.fixture
def no_parse(monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)


@pytest.fixture
def setup(fake_llm, no_parse, cfg, keys):
    cfg["retrieval"]["relevance_gate"] = 0.05
    p = make_profile()
    approve(p)
    return p


def _pipe(cl):
    return Pipeline(worker=Worker(clients=cl, use_docling=False), branches_factory=LocalBranches, notify=False)


def _fail_cluster_once(monkeypatch):
    """The first run fails after the harvest (as a quota error would); later runs cluster normally."""
    from horizonscan import pipeline as pl

    real, state = pl.cluster, {"failed": False}

    def flaky(*a, **k):
        if not state["failed"]:
            state["failed"] = True
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return real(*a, **k)
    monkeypatch.setattr(pl, "cluster", flaky)


def test_resume_reuses_every_source_and_the_stored_items(setup, monkeypatch):
    _fail_cluster_once(monkeypatch)
    first = _pipe(clients()).run(setup)
    assert first.status == "failed" and first.stage == "done"
    assert checkpoints.can_resume(first)

    again = clients()
    resumed = _pipe(again).run(setup, resume_from=first.run_id)

    assert all(c.calls == 0 for c in again.values())  # nothing searched again
    assert resumed.status in ("delivered", "held_for_review")
    assert resumed.resumed_from == first.run_id
    assert set(resumed.reused_sources) == {s for s, n in first.item_counts.items() if s in again}
    assert resumed.item_counts == first.item_counts
    assert (resumed.window_start, resumed.window_end) == (first.window_start, first.window_end)
    # The failed run's stored items are this run's new items, not duplicates of an earlier run.
    items = get_storage().all(Item)
    assert items and all(i.profile_runs[setup.id] == resumed.run_id for i in items)
    # Finished, so neither checkpoint is kept; the failed run is marked as resumed.
    assert get_storage().get(KV, f"checkpoint:{first.run_id}") is None
    assert get_storage().get(KV, f"checkpoint:{resumed.run_id}") is None
    assert not checkpoints.can_resume(first)
    assert checkpoints.resumed_by(first.run_id).run_id == resumed.run_id


def test_resume_searches_only_the_source_that_failed(setup, monkeypatch):
    _fail_cluster_once(monkeypatch)
    first = _pipe(clients(fail={"github"})).run(setup)
    assert first.status == "failed" and "github" in first.failed_sources

    again = clients()
    resumed = _pipe(again).run(setup, resume_from=first.run_id)
    assert again["github"].calls == 1
    assert again["arxiv"].calls == again["rss"].calls == again["hackernews"].calls == 0
    assert "github" not in resumed.reused_sources and "github" not in resumed.failed_sources
    assert resumed.item_counts.get("github", 0) > 0


def test_a_source_whose_search_changed_is_searched_again(setup, monkeypatch):
    _fail_cluster_once(monkeypatch)
    first = _pipe(clients()).run(setup)
    plan = latest_plan(setup.id)
    q = plan.query_for("arxiv")
    edit_plan(plan.plan_id, {"arxiv": {"terms": q.terms + ["agent memory"], "qualifiers": q.qualifiers}})
    decide(latest_plan(setup.id).plan_id, True)

    again = clients()
    resumed = _pipe(again).run(setup, resume_from=first.run_id)
    assert again["arxiv"].calls >= 1 and again["github"].calls == 0
    assert "arxiv" not in resumed.reused_sources


def test_an_embedding_failure_is_resumed_without_searching(setup, monkeypatch):
    from horizonscan import embeddings

    emb = embeddings.get_embedder()
    real, state = emb.embed_documents, {"n": 0}

    def quota(texts, *a, **k):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: embed_content_free_tier_requests")
        return real(texts, *a, **k)
    monkeypatch.setattr(emb, "embed_documents", quota)

    first = _pipe(clients()).run(setup)
    assert first.status == "failed" and "RESOURCE_EXHAUSTED" in first.error
    again = clients()
    resumed = _pipe(again).run(setup, resume_from=first.run_id)
    assert all(c.calls == 0 for c in again.values())
    assert resumed.status in ("delivered", "held_for_review")


def test_a_normal_run_after_success_is_not_resumable_and_the_window_moves_on(setup):
    run = _pipe(clients()).run(setup)
    assert run.status in ("delivered", "held_for_review")
    assert get_storage().get(KV, f"checkpoint:{run.run_id}") is None
    with pytest.raises(ValueError):
        _pipe(clients()).run(setup, resume_from=run.run_id)
    nxt = _pipe(clients()).window_for(setup, run.window_end)
    assert nxt[0] == run.window_end


def test_resume_run_guards_and_starts_a_worker(setup, monkeypatch):
    started = []
    monkeypatch.setattr(runner.subprocess, "Popen", lambda args, **kw: started.append(args))
    st = get_storage()
    ok = Run(profile_id=setup.id, status="delivered")
    st.put(ok)
    with pytest.raises(runner.CannotResume, match="only a failed run"):
        runner.resume_run(ok.run_id)

    failed = Run(profile_id=setup.id, status="failed")
    st.put(failed)
    run = runner.resume_run(failed.run_id)
    assert run.resumed_from == failed.run_id and run.status == "queued"
    assert started and started[0][-2:] == ["--resume-from", failed.run_id]
    run.status = "failed"
    st.put(run)
    with pytest.raises(runner.CannotResume, match="already resumed"):
        runner.resume_run(failed.run_id)


def test_runs_page_offers_resume_only_for_failed_runs(setup):
    st = get_storage()
    failed, ok = Run(profile_id=setup.id, status="failed"), Run(profile_id=setup.id, status="delivered")
    st.put(failed)
    st.put(ok)
    assert "resume-run" in str(runs_page.resume_control(failed, st))
    assert runs_page.resume_control(ok, st) is None
    assert "Resume" in str(runs_page.history_view())
    # A button re-drawn by the poll fires with no clicks: nothing starts.
    assert runs_page.resume_clicked({"type": "resume-run", "run": failed.run_id, "at": "table"}, None)[0] is runs_page.no_update


def test_profiles_step_3_offers_to_resume_the_failed_last_run(setup):
    from horizonscan.web.pages import profiles as profiles_page

    st = get_storage()
    failed = Run(profile_id=setup.id, status="failed", error="RuntimeError: 429 RESOURCE_EXHAUSTED")
    st.put(failed)
    page = str(profiles_page.schedule_view(setup, "approved"))
    assert "Resume the failed run" in page and "429 RESOURCE_EXHAUSTED" in page
    st.put(Run(profile_id=setup.id, status="delivered"))  # a later run went through: nothing to offer
    assert "Resume the failed run" not in str(profiles_page.schedule_view(setup, "approved"))
