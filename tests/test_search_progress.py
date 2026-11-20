"""Live progress for a source while it searches (dry runs and runs), and arXiv's date range in the query."""
from __future__ import annotations

from datetime import datetime, timezone

from helpers import approve, make_profile

from horizonscan import dry_run as dr
from horizonscan.embeddings import Embedder, hashing_embed
from horizonscan.ingestion import http
from horizonscan.ingestion.http import RateLimiter
from horizonscan.ingestion.sources import ArxivClient, HarvestContext
from horizonscan.retrieval.search_plan import make_plan


class Resp:
    def __init__(self, status, headers=None, content=b"<?xml version='1.0'?><feed xmlns='http://www.w3.org/2005/Atom'></feed>"):
        self.status_code, self.headers, self.content = status, headers or {}, content


def scripted(monkeypatch, responses, sent=None):
    class C:
        def get(self, url, params=None, headers=None, **kw):
            if sent is not None:
                sent.append(params)
            return responses.pop(0)
    monkeypatch.setattr(http, "client", lambda: C())
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    monkeypatch.setattr(RateLimiter, "acquire", lambda self: 0.0)


def test_arxiv_query_keeps_to_the_window(isolated, monkeypatch):
    p = make_profile()
    start = datetime(2026, 10, 20, 8, 5, tzinfo=timezone.utc)
    end = datetime(2026, 11, 19, 16, 30, tzinfo=timezone.utc)
    ctx = HarvestContext(profile=p, plan=approve(p), window_start=start, window_end=end, run_id="r")
    q = ArxivClient().build_query(ctx.query("arxiv"), p, start, end)
    assert "AND submittedDate:[202610200805 TO 202611191630]" in q
    assert "submittedDate" not in ArxivClient().build_query(ctx.query("arxiv"), p)  # no window, no range

    sent: list[dict] = []
    scripted(monkeypatch, [Resp(200)], sent)
    ArxivClient().harvest(ctx)
    assert "submittedDate:[202610200805 TO 202611191630]" in sent[0]["search_query"]


def test_arxiv_window_stamps_are_gmt():
    from datetime import timedelta
    from horizonscan.ingestion.sources import _arxiv_stamp

    pacific = timezone(timedelta(hours=-8))
    assert _arxiv_stamp(datetime(2026, 11, 19, 8, 0, tzinfo=pacific)) == "202611191600"


def test_title_lookup_has_no_date_range(isolated, monkeypatch):
    sent: list[dict] = []
    scripted(monkeypatch, [Resp(200)], sent)
    ArxivClient().search_title("Shared memory for agents")
    assert "submittedDate" not in sent[0]["search_query"]


def test_get_reports_waits_and_retries_without_parameters(isolated, monkeypatch):
    notes: list[str] = []
    scripted(monkeypatch, [Resp(429), Resp(200)])
    token = http.PROGRESS.set(notes.append)
    try:
        http.get("https://export.arxiv.org/api/query", params={"search_query": "all:agents", "key": "SECRETVALUE"},
                 limiter=RateLimiter("arxiv", 3.0), backoff=5.0)
    finally:
        http.PROGRESS.reset(token)
    assert notes[0] == "waiting its turn at export.arxiv.org: one request every 3 s"
    assert notes[1] == "request sent to export.arxiv.org, waiting for the reply"
    assert notes[2].startswith("export.arxiv.org answered HTTP 429; trying again in ")
    assert notes[2].endswith("(attempt 2 of 5)")
    assert notes[-1] == "request sent to export.arxiv.org, waiting for the reply (attempt 2 of 5)"
    assert not any("SECRETVALUE" in n or "agents" in n for n in notes)


def test_report_is_silent_without_a_watcher_and_never_raises():
    http.report("nobody is watching")  # no error
    token = http.PROGRESS.set(lambda note: 1 / 0)
    try:
        http.report("a broken watcher")  # swallowed
    finally:
        http.PROGRESS.reset(token)


def test_dry_run_row_shows_what_the_source_is_doing(keys, monkeypatch):
    """While a source searches, its row says what it is doing; the note is cleared when it finishes."""
    from horizonscan.web.pages.profiles import dry_view

    p = make_profile(sources=["arxiv"])
    plan = make_plan(p, use_llm=False)
    seen: dict = {}
    progress_box: dict = {}

    class Slow:
        name = "arxiv"

        def harvest(self, ctx):
            http.report("arxiv answered HTTP 429; trying again in 9 s (attempt 2 of 5)")
            d = progress_box["d"]
            seen["note"] = d.sources[0].note
            seen["page"] = str(dry_view(d))
            return []

    s, e, first = dr.run_window(p, plan=plan)
    progress = dr.DryRun(p.id, s, e, first, dr.plan_checks(p, plan, False))
    progress_box["d"] = progress
    out = dr.dry_run(p, plan, clients={"arxiv": Slow()}, embedder=Embedder(mode="fake", backend=hashing_embed),
                     progress=progress)
    assert seen["note"] == "arxiv answered HTTP 429; trying again in 9 s (attempt 2 of 5)"
    assert "trying again in 9 s" in seen["page"]
    assert out.sources[0].note == "" and "note" not in dr.saved_results(p.id)["sources"]["arxiv"]


def test_run_activity_shows_the_source_note(isolated, monkeypatch):
    from helpers import window
    from horizonscan.ingestion.worker import IngestResult, Worker
    from horizonscan.observability import activity
    from horizonscan.schemas import Run

    notes: list[tuple] = []
    real_item = activity.Activity.item

    def spy(self, name, state, note=""):
        notes.append((name, state, note))
        return real_item(self, name, state, note)
    monkeypatch.setattr(activity.Activity, "item", spy)

    class Src:
        name = "arxiv"

        def harvest(self, ctx):
            http.report("waiting its turn at export.arxiv.org: one request every 3 s")
            return []

    p = make_profile(sources=["arxiv"])
    s, e = window()
    run = Run(profile_id=p.id, window_start=s, window_end=e, status="running")
    w = Worker(clients={"arxiv": Src()}, embedder=Embedder(mode="fake", backend=hashing_embed),
               check_source_keys=False)
    w.harvest(p, approve(p), run, s, e, IngestResult())
    assert ("arxiv", activity.RUNNING, "waiting its turn at export.arxiv.org: one request every 3 s") in notes
    assert http.PROGRESS.get() is None  # reset after the source


def test_window_end_rounds_up_to_the_minute():
    from horizonscan.ingestion.sources import _arxiv_stamp

    end = datetime(2026, 11, 19, 16, 30, 42, tzinfo=timezone.utc)
    assert _arxiv_stamp(end, round_up=True) == "202611191631"
    assert _arxiv_stamp(end) == "202611191630"  # the start truncates
    assert _arxiv_stamp(end.replace(second=0), round_up=True) == "202611191630"


def test_timeout_note_names_only_the_error_type(isolated, monkeypatch):
    import httpx

    calls = {"n": 0}

    class C:
        def get(self, url, params=None, headers=None, **kw):
            calls["n"] += 1
            if calls["n"] == 1:
                raise httpx.ReadTimeout("timed out reading https://proxy.example/?token=SECRETVALUE")
            return Resp(200)
    monkeypatch.setattr(http, "client", lambda: C())
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    notes: list[str] = []
    token = http.PROGRESS.set(notes.append)
    try:
        http.get("https://export.arxiv.org/api/query", params={"search_query": "x"})
    finally:
        http.PROGRESS.reset(token)
    retry = [n for n in notes if "trying again" in n]
    assert retry and retry[0].startswith("no answer from export.arxiv.org (ReadTimeout); trying again in ")
    assert not any("SECRETVALUE" in n or "proxy" in n for n in notes)


def test_a_failing_source_does_not_leave_its_watcher_on_the_thread(isolated):
    from helpers import window
    from horizonscan.ingestion.worker import IngestResult, Worker
    from horizonscan.schemas import Run

    class Bad:
        name = "arxiv"

        def harvest(self, ctx):
            http.report("about to fail")
            raise RuntimeError("boom")

    p = make_profile(sources=["arxiv"])
    s, e = window()
    run = Run(profile_id=p.id, window_start=s, window_end=e, status="running")
    res = IngestResult()
    Worker(clients={"arxiv": Bad()}, embedder=Embedder(mode="fake", backend=hashing_embed),
           check_source_keys=False).harvest(p, approve(p), run, s, e, res)
    assert "arxiv" in res.failed_sources and http.PROGRESS.get() is None
