"""Dry run: search with the plan for real, change nothing, report per source."""
from __future__ import annotations

from helpers import clients, make_profile

from horizonscan import dry_run as dr
from horizonscan.embeddings import Embedder, hashing_embed
from horizonscan.retrieval.search_plan import apply_edits, latest_plan, make_plan
from horizonscan.schemas import KV, Alert, Chunk, Item, Run, SearchPlan, TraceRecord
from horizonscan.storage import get_storage


def _counts():
    st = get_storage()
    return {cls.__name__: st.count(cls) for cls in (Item, Chunk, Run, TraceRecord, Alert, SearchPlan, KV)}


def test_dry_run_reports_each_source_and_changes_nothing(keys):
    p = make_profile(sources=["arxiv", "github", "rss", "hackernews"])
    plan = make_plan(p, use_llm=False)
    before = _counts()

    report = dr.dry_run(p, plan, clients=clients(fail={"github"}),
                        embedder=Embedder(mode="fake", backend=hashing_embed))

    assert report.status == "done" and report.first_run
    by = {c.source: c for c in report.sources}
    assert by["github"].status == "failed" and "503" in by["github"].error
    assert by["arxiv"].status == "ok" and by["arxiv"].items > 0 and by["arxiv"].samples
    assert all(c.on_topic is not None for c in report.sources if c.items)
    assert report.total == sum(c.items for c in report.sources)
    assert any("Required keys are set" in t for _, t in report.checks)
    assert any("Tree-of-Thought" in t for t in report.later)
    assert _counts() == before  # no items, chunks, runs, traces, alerts, plans or baselines written to the real database


def test_dry_run_uses_unsaved_edits_and_flags_empty_sources(keys):
    p = make_profile(sources=["arxiv", "hackernews"])
    plan = make_plan(p, use_llm=False)
    trial = plan.model_copy(deep=True)
    apply_edits(trial, p, {"hackernews": {"terms": ["zzz-no-such-term"], "qualifiers": {}}})

    empty = {"arxiv": clients()["arxiv"], "hackernews": type(clients()["hackernews"])("hackernews", [])}
    report = dr.dry_run(p, trial, clients=empty, embedder=Embedder(mode="fake", backend=hashing_embed))
    by = {c.source: c for c in report.sources}
    assert by["hackernews"].status == "empty" and by["arxiv"].status == "ok"
    assert latest_plan(p.id).query_for("hackernews").terms != ["zzz-no-such-term"]  # the edit was never saved


def test_dry_run_without_keys_says_what_a_real_run_needs(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    p = make_profile(sources=["arxiv"])
    report = dr.dry_run(p, make_plan(p, use_llm=False), clients=clients())
    text = " ".join(t for _, t in report.checks)
    assert report.status == "done"
    assert "blocked until these keys are set: ANTHROPIC_API_KEY, GEMINI_API_KEY" in text
    assert "cannot estimate how many results are on the topic" in text
    assert report.sources[0].on_topic is None and report.sources[0].items > 0


def test_dry_run_page_view(keys):
    from horizonscan.web.pages.profiles import dry_view

    p = make_profile(sources=["arxiv", "github"])
    report = dr.dry_run(p, make_plan(p, use_llm=False), clients=clients(fail={"github"}),
                        embedder=Embedder(mode="fake", backend=hashing_embed))
    text = str(dry_view(report))
    assert "1 source(s) need a look: github" in text and "Nothing real changes" in text
    assert "What a real run would do next" in text


def test_dry_run_setup_failure_never_stays_running(keys, monkeypatch):
    """agy review of #2: an error before the harvest still ends the dry run as failed, so it cannot block."""
    p = make_profile(sources=["arxiv"])
    plan = make_plan(p, use_llm=False)
    monkeypatch.setattr(dr, "readiness", lambda profile: (_ for _ in ()).throw(RuntimeError("db gone")))
    progress = dr.DryRun(p.id, *dr.run_window(p)[:2], True, [dr.SourceCheck("arxiv")])
    out = dr.dry_run(p, plan, clients=clients(), progress=progress)
    assert out.status == "failed" and "db gone" in out.error
    assert all(c.status == "waiting" for c in out.sources)


def test_dry_run_keeps_edit_warnings_while_polling(keys, monkeypatch):
    """agy review of #2: warnings about edits live on the dry run, so each progress refresh still shows them."""
    import functools
    import time

    offline = functools.partial(dr.dry_run, clients=clients(), embedder=Embedder(mode="fake", backend=hashing_embed))
    monkeypatch.setattr(dr, "dry_run", offline)  # the background thread uses the offline sources

    from horizonscan.web.pages.profiles import dry_view

    p = make_profile(sources=["arxiv"])
    plan = make_plan(p, use_llm=False)
    progress = dr.start(p, plan, warnings=["arxiv: 'language' is not a qualifier this source accepts."])
    assert "Not used in this dry run" in str(dry_view(progress))
    for _ in range(100):
        if dr.latest(p.id).status != "running":
            break
        time.sleep(0.1)
    final = dr.latest(p.id)
    assert final.status == "done" and "'language' is not a qualifier" in str(dry_view(final))
