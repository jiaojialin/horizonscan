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
    counts = {cls.__name__: st.count(cls) for cls in (Item, Chunk, Run, TraceRecord, Alert, SearchPlan)}
    counts["KV"] = sorted(k.key for k in st.find(KV))
    return counts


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
    after = _counts()
    # Only the dry run's own result is kept; no items, chunks, runs, traces, alerts, plans or baselines.
    assert after["KV"] == sorted(before["KV"] + [f"dryrun:{p.id}"])
    assert {k: v for k, v in after.items() if k != "KV"} == {k: v for k, v in before.items() if k != "KV"}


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
    import re

    headers = re.findall(r"Th\((?:children=)?'([^']*)'", text)
    assert headers[:4] == ["Source", "Result", "Searched with", "Items"] and headers[-1] == "Searched"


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


class Counting:
    """Wraps fixture clients and counts which sources were searched."""

    def __init__(self, fail=None):
        self.inner = clients(fail=fail)
        self.calls: list[str] = []
        outer = self

        class Wrapped:
            def __init__(self, name):
                self.name, self._c = name, outer.inner[name]

            def harvest(self, ctx):
                outer.calls.append(self.name)
                return self._c.harvest(ctx)

            def __getattr__(self, attr):
                return getattr(self._c, attr)

        self.clients = {n: Wrapped(n) for n in self.inner}


def test_second_dry_run_only_searches_failed_changed_and_unchecked(keys):
    from horizonscan.retrieval.search_plan import edit_plan

    fake = Embedder(mode="fake", backend=hashing_embed)
    p = make_profile(sources=["arxiv", "github", "rss", "hackernews"])
    plan = make_plan(p, use_llm=False)
    first = Counting(fail={"github"})
    r1 = dr.dry_run(p, plan, clients=first.clients, embedder=fake)
    assert sorted(set(first.calls)) == ["arxiv", "github", "hackernews", "rss"]
    assert {c.source: c.status for c in r1.sources}["github"] == "failed"

    second = Counting()
    r2 = dr.dry_run(p, plan, clients=second.clients, embedder=fake)
    assert set(second.calls) == {"github"}  # only the failed source is searched again
    by = {c.source: c for c in r2.sources}
    assert by["github"].status == "ok" and not by["github"].reused
    assert by["arxiv"].reused and by["arxiv"].items == {c.source: c for c in r1.sources}["arxiv"].items
    assert sorted(r2.reused) == ["arxiv", "hackernews", "rss"]

    # Changing a source's terms means its earlier result no longer applies.
    plan, _ = edit_plan(plan.plan_id, {"hackernews": {"terms": ["agent memory"], "qualifiers": {}}})
    third = Counting()
    dr.dry_run(p, plan, clients=third.clients, embedder=fake)
    assert set(third.calls) == {"hackernews"}  # (searched twice when it expands its terms, as a run does)

    # Dry run all searches everything again.
    fourth = Counting()
    dr.dry_run(p, plan, clients=fourth.clients, embedder=fake, rerun_all=True)
    assert sorted(set(fourth.calls)) == ["arxiv", "github", "hackernews", "rss"]


def test_saved_results_expire_and_survive_a_restart(keys, cfg):
    from datetime import datetime, timedelta, timezone

    fake = Embedder(mode="fake", backend=hashing_embed)
    p = make_profile(sources=["arxiv"])
    plan = make_plan(p, use_llm=False)
    dr.dry_run(p, plan, clients=clients(), embedder=fake)
    later = datetime.now(timezone.utc) + timedelta(hours=float(cfg["dry_run"]["reuse_hours"]) + 1)
    assert not dr.plan_checks(p, plan, now=later)[0].reused  # too old: searched again
    assert dr.plan_checks(p, plan)[0].reused

    dr._runs.clear()  # as after a web app restart: the saved result is still shown
    shown = dr.latest(p.id)
    assert shown.status == "done" and shown.sources[0].status == "ok" and shown.sources[0].reused


def test_dry_run_records_what_each_source_sent_with_secrets_masked(keys, monkeypatch):
    from horizonscan.ingestion import http
    from horizonscan.web.pages.profiles import dry_view

    class Resp:
        status_code = 200
        headers = {}
        content = b"<feed/>"

    monkeypatch.setattr(http, "client", lambda: type("C", (), {"get": lambda self, *a, **k: Resp()})())

    class Api:
        name = "youtube"

        def harvest(self, ctx):
            http.get("https://www.googleapis.com/youtube/v3/search",
                     params={"q": "cloud agent demo", "key": "AIzaSECRETSECRET", "maxResults": 25})  # gitleaks:allow (fake)
            return []

    p = make_profile(sources=["arxiv", "youtube"])
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIzaSECRETSECRET")  # gitleaks:allow (fake)
    plan = make_plan(p, use_llm=False)
    report = dr.dry_run(p, plan, clients={"arxiv": clients()["arxiv"], "youtube": Api()},
                        embedder=Embedder(mode="fake", backend=hashing_embed))
    yt = {c.source: c for c in report.sources}["youtube"]
    assert yt.requests == [{"url": "https://www.googleapis.com/youtube/v3/search",
                            "params": {"q": "cloud agent demo", "key": "•••", "maxResults": "25"}, "kind": "api"}]
    assert yt.terms == plan.query_for("youtube").terms
    page = str(dry_view(report))
    assert "AIzaSECRET" not in page and "What was sent (1 request)" in page
    assert "#plan-row-youtube" in page and "Edit terms" in page
    assert "AIzaSECRET" not in str(dr.saved_results(p.id))


def test_on_topic_column_lists_the_items(keys):
    from horizonscan.web.pages.profiles import dry_view

    p = make_profile(sources=["arxiv"])
    report = dr.dry_run(p, make_plan(p, use_llm=False), clients=clients(),
                        embedder=Embedder(mode="fake", backend=hashing_embed))
    arxiv = report.sources[0]
    assert len(arxiv.on_topic_items) == arxiv.on_topic
    assert len(arxiv.on_topic_items) + len(arxiv.off_topic_items) == min(arxiv.items, 2 * dr.MAX_LISTED)
    assert len(arxiv.item_list) == arxiv.items
    page = str(dry_view(report))
    first = (arxiv.on_topic_items or arxiv.off_topic_items)[0]["title"]
    assert first in page and "Details" in page


def test_reused_results_keep_the_on_topic_threshold(keys, cfg):
    """agy review of #2: a dry run that embeds nothing new must not show or save a 0.00 threshold."""
    from horizonscan.web.pages.profiles import dry_view

    fake = Embedder(mode="fake", backend=hashing_embed)
    p = make_profile(sources=["arxiv"])
    plan = make_plan(p, use_llm=False)
    dr.dry_run(p, plan, clients=clients(), embedder=fake)
    again = dr.dry_run(p, plan, clients=clients(), embedder=fake)  # everything reused, nothing embedded
    gate = float(cfg["retrieval"]["relevance_gate"])
    assert again.reused == ["arxiv"] and again.gate == gate
    text = str(dry_view(again))
    assert "0.00" not in text and f"at least {gate:.2f}" in text
    dr._runs.clear()
    assert dr.latest(p.id).gate == gate


def test_switching_back_to_a_running_dry_run_resumes_polling(keys):
    """agy review of #2: picking a profile whose dry run is running turns polling back on."""
    from horizonscan.web.app import create_app

    app = create_app(start_scheduler=False)
    cb = next(v for k, v in app.callback_map.items() if "dry-tick.disabled" in k and "plan-result" in k)
    p = make_profile(sources=["arxiv"])
    dr._runs[p.id] = dr.DryRun(p.id, *dr.run_window(p)[:2], True, [dr.SourceCheck("arxiv", status="running")])
    try:
        view, flash, disabled, refresh, confirm, pending = cb["callback"].__wrapped__(p.id)
        assert disabled is False and "in progress" in str(view) and refresh == {}  # Refresh shown while running
        dr._runs[p.id].status = "done"
        out = cb["callback"].__wrapped__(p.id)
        assert out[2] is True and out[3] == {"display": "none"}
    finally:
        dr._runs.pop(p.id, None)


def test_library_sources_also_show_what_was_sent(keys, monkeypatch):
    """OpenReview (openreview-py) and Arena (datasets) bypass http.get, so they log their requests themselves."""
    import sys
    import types

    from horizonscan.ingestion.leaderboards import ArenaClient
    from horizonscan.ingestion.sources import OpenReviewClient
    from horizonscan.web.pages.profiles import dry_view

    class FakeOR:
        def __init__(self, baseurl):
            pass

        def search_notes(self, **kw):
            return []

    monkeypatch.setitem(sys.modules, "openreview", types.SimpleNamespace(api=types.SimpleNamespace(OpenReviewClient=FakeOR)))
    monkeypatch.setitem(sys.modules, "datasets", types.SimpleNamespace(load_dataset=lambda *a, **k: []))
    p = make_profile(sources=["openreview", "arena"])
    report = dr.dry_run(p, make_plan(p, use_llm=False), clients={"openreview": OpenReviewClient(), "arena": ArenaClient()},
                        embedder=Embedder(mode="fake", backend=hashing_embed))
    by = {c.source: c for c in report.sources}
    assert by["openreview"].status == "empty"
    assert by["openreview"].requests[0]["url"] == "https://api2.openreview.net/notes/search"
    assert by["openreview"].requests[0]["params"]["term"] == make_plan(p, use_llm=False).query_for("openreview").terms[0]
    assert by["arena"].requests and by["arena"].requests[0]["kind"] == "dataset"
    page = str(dry_view(report))
    assert "notes/search?term=" in page and "dataset https://huggingface.co/datasets/lmarena-ai/leaderboard-dataset" in page


def test_reused_result_without_requests_says_so(keys):
    from horizonscan.web.pages.profiles import dry_view

    p = make_profile(sources=["arxiv"])
    old = dr.DryRun(p.id, *dr.run_window(p)[:2], True,
                    [dr.SourceCheck("arxiv", status="empty", reused=True, checked_at="2026-11-18T10:00:00+00:00")],
                    status="done")
    assert "not recorded for this earlier result" in str(dry_view(old))


def test_on_topic_appears_per_source_while_the_dry_run_is_going(keys):
    """Each source's on-topic estimate is ready as soon as it finishes, not after the last source."""
    fake = Embedder(mode="fake", backend=hashing_embed)
    p = make_profile(sources=["arxiv", "hackernews"])
    plan = make_plan(p, use_llm=False)
    progress = dr.DryRun(p.id, *dr.run_window(p)[:2], True, dr.plan_checks(p, plan, rerun_all=True))
    seen = {}
    inner = clients()

    class Watch:
        name = "hackernews"

        def harvest(self, ctx):
            import time

            # Sources run at once: wait (while hackernews is still running) for arxiv's estimate to show.
            deadline = time.monotonic() + 5
            while progress.sources[0].on_topic is None and time.monotonic() < deadline:
                time.sleep(0.01)
            seen["arxiv_on_topic"] = progress.sources[0].on_topic
            seen["hackernews_running"] = progress.sources[1].status == "running"
            return inner["hackernews"].harvest(ctx)

    dr.dry_run(p, plan, clients={"arxiv": inner["arxiv"], "hackernews": Watch()}, embedder=fake, progress=progress)
    assert seen["arxiv_on_topic"] is not None and seen["hackernews_running"]
    assert progress.sources[1].on_topic is not None


def test_searched_column_says_this_run_or_reused(keys):
    from horizonscan.web.pages.profiles import dry_view

    fake = Embedder(mode="fake", backend=hashing_embed)
    p = make_profile(sources=["arxiv"])
    plan = make_plan(p, use_llm=False)
    first = str(dry_view(dr.dry_run(p, plan, clients=clients(), embedder=fake)))
    assert "this run · " in first and " s'" in first.replace('"', "'") and "now," not in first
    second = str(dry_view(dr.dry_run(p, plan, clients=clients(), embedder=fake)))
    assert "reused from " in second and "Click Dry run all to search it again" in second
    assert "polite waits between requests" in second  # the column header explains both


def test_dry_run_asks_for_confirmation_first(keys):
    """Dry run / Dry run all show what will be searched and reused, and start only on Start dry run."""
    from horizonscan.web.pages.profiles import confirm_text

    fake = Embedder(mode="fake", backend=hashing_embed)
    p = make_profile(sources=["arxiv", "rss"])
    plan = make_plan(p, use_llm=False)
    text = str(confirm_text(p, plan, [], False))
    assert "Start the dry run?" in text and "Will search: " in text and "arxiv, rss" in text
    assert "Nothing real changes" in text and "RSS reads every feed" in text

    dr.dry_run(p, plan, clients=clients(), embedder=fake)
    again = str(confirm_text(p, plan, ["arxiv: 'language' is not a qualifier"], False))
    assert "nothing (all results are reused)" in again and "Will reuse earlier results for: arxiv, rss" in again
    assert "Not used: arxiv: 'language'" in again
    everything = str(confirm_text(p, plan, [], True))
    assert "Dry run all: search every source again?" in everything and "arxiv, rss" in everything


def test_dry_run_buttons_only_open_the_confirmation(keys, monkeypatch):
    from horizonscan.web.app import create_app

    started = []
    monkeypatch.setattr(dr, "start", lambda *a, **k: started.append(k) or dr.DryRun(
        "x", *dr.run_window(make_profile(sources=["arxiv"]))[:2], True, [], status="done"))
    app = create_app(start_scheduler=False)
    ask = next(v for k, v in app.callback_map.items() if "dry-confirm-text.children" in k)["callback"].__wrapped__
    go = next(v for k, v in app.callback_map.items() if k.startswith("..dry-view.children...dry-tick.disabled"))
    p = make_profile(sources=["arxiv"])
    plan = make_plan(p, use_llm=False)
    edits = ([{"type": "plan-terms", "source": "arxiv"}], [", ".join(plan.query_for("arxiv").terms)],
             [{"type": "plan-quals", "source": "arxiv"}], [""], [])

    from dash._callback_context import context_value
    from dash._utils import AttributeDict

    def call(fn, trigger, *args):
        token = context_value.set(AttributeDict(triggered_inputs=[{"prop_id": f"{trigger}.n_clicks", "value": 1}]))
        try:
            return fn(*args)
        finally:
            context_value.reset(token)

    style, text, pending = call(ask, "dry-run-all", None, 1, None, p.id, *edits)
    assert style == {} and pending == {"all": True} and "Dry run all" in str(text) and not started
    style, _, pending = call(ask, "dry-confirm-cancel", None, 1, 1, p.id, *edits)
    assert style == {"display": "none"} and pending is None and not started
    call(go["callback"].__wrapped__, "dry-confirm-go", 1, {"all": True}, p.id, *edits)
    assert started and started[0]["rerun_all"] is True


def test_dry_run_checks_sources_at_once_and_keeps_each_ones_requests(keys, monkeypatch):
    import threading

    from horizonscan.ingestion import http

    class Resp:
        status_code = 200
        headers = {}
        content = b"<feed/>"

    monkeypatch.setattr(http, "client", lambda: type("C", (), {"get": lambda self, *a, **k: Resp()})())
    both = threading.Barrier(2, timeout=5)  # only passes if the two sources are searched at the same time

    class Api:
        def __init__(self, name):
            self.name = name

        def harvest(self, ctx):
            http.get(f"https://example.org/{self.name}", params={"q": self.name})
            both.wait()
            return []

    p = make_profile(sources=["github", "hackernews"])
    plan = make_plan(p, use_llm=False)
    report = dr.dry_run(p, plan, clients={"github": Api("github"), "hackernews": Api("hackernews")},
                        embedder=Embedder(mode="fake", backend=hashing_embed))
    by = {c.source: c for c in report.sources}
    assert [c.source for c in report.sources] == ["github", "hackernews"]  # the profile's order
    assert by["github"].status == by["hackernews"].status == "empty", (by["github"].error, by["hackernews"].error)
    assert [r["url"] for r in by["github"].requests] == ["https://example.org/github"]
    assert [r["url"] for r in by["hackernews"].requests] == ["https://example.org/hackernews"]
