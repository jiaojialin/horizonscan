"""The harvest searches sources in parallel, with the same results as one after another."""
from __future__ import annotations

import threading
import time

from helpers import approve, make_profile, new_run

from fakes import FixtureClient, fixture_clients
from horizonscan import storage as storage_mod
from horizonscan.ingestion import http
from horizonscan.ingestion.worker import IngestResult, Worker
from horizonscan.retrieval.search_plan import latest_plan
from horizonscan.schemas import Alert
from horizonscan.storage import Storage, get_storage, use_storage


class SlowClient(FixtureClient):
    """Takes a while, and records how many searches overlap."""

    active = 0
    peak = 0
    lock = threading.Lock()

    def __init__(self, base: FixtureClient, seconds: float = 0.3):
        super().__init__(base.name, base._items, base.fail)
        self.seconds = seconds
        self.saw_storage = None

    def harvest(self, ctx):
        cls = SlowClient
        with cls.lock:
            cls.active += 1
            cls.peak = max(cls.peak, cls.active)
        try:
            self.saw_storage = storage_mod.get_storage()
            ctx.plan.queries = []  # query expansion edits the plan; a thread must only see its own copy
            time.sleep(self.seconds)
            return super().harvest(ctx)
        finally:
            with cls.lock:
                cls.active -= 1


def _slow(fail=None):
    SlowClient.active = SlowClient.peak = 0
    return {n: SlowClient(c) for n, c in fixture_clients(fail).items()}


def _harvest(cl, cfg, workers):
    cfg["ingestion"]["parallel_sources"] = workers
    p = make_profile()
    approve(p)
    plan = latest_plan(p.id)
    run = new_run(p)
    res = IngestResult()
    items = Worker(clients=cl, use_docling=False).harvest(p, plan, run, run.window_start, run.window_end, res)
    return items, res, plan


def test_sources_are_searched_at_once_with_the_same_result(cfg):
    t = time.monotonic()
    par_items, par, plan = _harvest(_slow(), cfg, 4)
    took = time.monotonic() - t
    assert SlowClient.peak >= 2 and took < 4 * 0.3  # overlapped, not one after another
    assert plan.queries  # the shared plan was not changed by any thread

    seq_items, seq, _ = _harvest(_slow(), cfg, 1)
    assert SlowClient.peak == 1
    assert [i.item_id for i in par_items] == [i.item_id for i in seq_items]  # same order: the profile's
    assert par.item_counts == seq.item_counts


def test_one_failing_source_does_not_stop_the_others(cfg):
    items, res, _ = _harvest(_slow(fail={"github"}), cfg, 4)
    assert "github" in res.failed_sources and set(res.item_counts) == {"arxiv", "rss", "hackernews"}
    assert items
    assert any("github failed" in a.message for a in get_storage().all(Alert))


def test_threads_use_the_callers_storage(cfg, tmp_path):
    scratch = Storage(tmp_path / "scratch.sqlite")
    cl = _slow()
    with use_storage(scratch):
        cfg["ingestion"]["parallel_sources"] = 4
        p = make_profile()
        approve(p)
        run = new_run(p)
        Worker(storage=scratch, clients=cl, use_docling=False).harvest(
            p, latest_plan(p.id), run, run.window_start, run.window_end, IngestResult())
    assert all(c.saw_storage is scratch for c in cl.values())


def test_page_fetches_wait_per_site_not_for_each_other(cfg, monkeypatch):
    cfg["polite_fetch"]["min_delay_seconds"] = 0.4

    class Resp:
        status_code, text, content = 200, "<html></html>", b""

    monkeypatch.setattr(http.client(), "get", lambda url, **kw: Resp())
    f = http.PoliteFetcher(get_storage(), "run_x")
    monkeypatch.setattr(f, "_robots_for", lambda url: None)
    f.fetch("https://a.example/1")

    times = {}

    def go(url):
        t = time.monotonic()
        f.fetch(url)
        times[url] = time.monotonic() - t
    slow = threading.Thread(target=go, args=("https://a.example/2",))  # must wait a.example's delay
    slow.start()
    time.sleep(0.05)  # it now holds a.example's lock while it waits
    go("https://c.example/1")  # another site: no reason to wait
    slow.join()
    assert times["https://a.example/2"] >= 0.25  # the per-site delay still holds
    assert times["https://c.example/1"] < 0.15, times  # and does not hold up other sites


def test_rss_feeds_download_at_once_and_parse_in_order(cfg, monkeypatch):
    from horizonscan.ingestion import sources
    from horizonscan.ingestion.http import SourceError

    cfg["ingestion"]["parallel_feeds"] = 8
    feeds = [f"https://site{i}.example/feed" for i in range(5)]

    def slow_get(url, **kw):
        time.sleep(0.3)
        if "site2" in url:
            raise SourceError("site2: HTTP 503")
        return url
    monkeypatch.setattr(sources, "get", slow_get)
    t = time.monotonic()
    out = sources.fetch_feeds(feeds)
    assert time.monotonic() - t < 0.9  # five 0.3 s downloads at once, not 1.5 s
    assert [u for u, _ in out] == feeds and out[0][1] == feeds[0]
    assert isinstance(out[2][1], SourceError)


def test_ipv4_comes_first_only_when_ipv6_does_not_connect(monkeypatch):
    import socket

    from horizonscan import net

    v6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2600::1", 443, 0, 0))
    v4a = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.2.3.4", 443))
    v4b = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("5.6.7.8", 443))
    monkeypatch.setattr(net, "_original_getaddrinfo", lambda *a, **k: [v6, v4a, v4b])
    monkeypatch.setattr(net, "_installed", False)
    monkeypatch.setattr(socket, "getaddrinfo", socket.getaddrinfo)  # restored after the test

    monkeypatch.setattr(net, "ipv6_works", lambda: True)
    assert net.prefer_ipv4_if_needed("auto") is False and not net._installed
    assert net.prefer_ipv4_if_needed("any") is False

    monkeypatch.setattr(net, "ipv6_works", lambda: False)
    assert net.prefer_ipv4_if_needed("auto") is True
    assert socket.getaddrinfo("example.org", 443) == [v4a, v4b, v6]  # IPv4 first, IPv6 still there


def test_live_line_never_shows_more_running_than_threads(cfg, monkeypatch):
    from horizonscan.observability import activity

    lines: list[str] = []
    real = activity.Activity.line

    def spy(self, text, keep_timer=False):
        if text.startswith("Searching"):
            lines.append(text)
        return real(self, text, keep_timer)

    monkeypatch.setattr(activity.Activity, "line", spy)
    _harvest(_slow(), cfg, 2)  # four sources, two threads
    assert lines
    for text in lines:
        names = text.split("Searching ", 1)[1].split(" (", 1)[0].split(", ")
        assert len(names) <= 2, text
    done = [int(t.rsplit("(", 1)[1].split(" of")[0]) for t in lines]
    assert done == sorted(done)  # counts only go up, however the threads interleave


def test_ipv4_note_is_logged_after_logging_is_set_up(monkeypatch, caplog):
    import logging

    from horizonscan import cli, net

    order: list[str] = []
    monkeypatch.setattr(logging, "basicConfig", lambda **kw: order.append("logging"))
    monkeypatch.setattr(net, "prefer_ipv4_if_needed", lambda *a, **k: order.append("ipv4"))
    try:
        cli.main(["--help"])
    except SystemExit:
        pass
    assert order[:2] == ["logging", "ipv4"]
