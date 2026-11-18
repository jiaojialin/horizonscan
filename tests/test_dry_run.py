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
