"""arXiv: its own longer timeout, a long wait after a timeout (arXiv is still busy with the abandoned request),
fewer retries, and a circuit breaker shared by every run and dry run."""
from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

from horizonscan.ingestion import http
from horizonscan.ingestion.http import CircuitBreaker, RateLimiter, SourceError
from horizonscan.ingestion.sources import ArxivClient
from horizonscan.storage import Storage, use_storage

FEED = b"<?xml version='1.0'?><feed xmlns='http://www.w3.org/2005/Atom'></feed>"


class Resp:
    def __init__(self, status):
        self.status_code, self.headers, self.content = status, {}, FEED


@pytest.fixture
def net(monkeypatch):
    """Scripted outcomes (a status code or an exception); records each request's timeout and every sleep."""
    state = {"script": [], "timeouts": [], "sleeps": []}

    class C:
        def get(self, url, params=None, headers=None, timeout=None):
            state["timeouts"].append(timeout)
            nxt = state["script"].pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return Resp(nxt)
    monkeypatch.setattr(http, "client", lambda: C())
    monkeypatch.setattr(http.time, "sleep", lambda s: state["sleeps"].append(s))
    monkeypatch.setattr(RateLimiter, "acquire", lambda self: 0.0)
    return state


def test_arxiv_uses_its_own_timeout_and_waits_long_after_one(isolated, net):
    net["script"] = [httpx.ReadTimeout("slow"), 200]
    assert ArxivClient().search("all:agents", 10) == []
    assert net["timeouts"] == [90.0, 90.0]
    assert net["sleeps"] == [60.0]  # not the 2.5-5 s backoff: the abandoned request may still be running


def test_a_429_still_backs_off_normally(isolated, net):
    net["script"] = [429, 200]
    ArxivClient().search("all:agents", 10)
    assert 2.5 <= net["sleeps"][0] <= 5.0


def test_arxiv_gives_up_after_two_retries(isolated, net):
    net["script"] = [429, 429, 429]
    with pytest.raises(SourceError):
        ArxivClient().search("all:agents", 10)
    assert len(net["timeouts"]) == 3


def test_other_apis_keep_the_shared_timeout(isolated, net):
    net["script"] = [200]
    http.get("https://api.example.org/x")
    assert net["timeouts"] == [None]  # the shared client's own timeout


def test_breaker_pauses_arxiv_after_two_failed_searches_and_a_success_resets_it(isolated, net, monkeypatch):
    net["script"] = [429] * 6
    for _ in range(2):
        with pytest.raises(SourceError):
            ArxivClient().search("all:agents", 10)
    sent = len(net["timeouts"])
    with pytest.raises(SourceError, match="paused"):
        ArxivClient().search_title("Shared memory for agents")  # a new client, as a new run makes: nothing sent
    assert len(net["timeouts"]) == sent

    later = time.time() + 31 * 60
    monkeypatch.setattr(http.time, "time", lambda: later)
    net["script"] = [200]
    ArxivClient().search("all:agents", 10)  # cooldown over: tried again, and it worked
    assert CircuitBreaker("arxiv", 2, 1800)._state() == {}


def test_one_failed_search_then_a_good_one_does_not_trip_it(isolated, net):
    net["script"] = [429, 429, 429, 200, 429, 429, 429]
    with pytest.raises(SourceError):
        ArxivClient().search("a", 10)
    ArxivClient().search("b", 10)
    with pytest.raises(SourceError):
        ArxivClient().search("c", 10)
    assert "open_until" not in CircuitBreaker("arxiv", 2, 1800)._state()


def test_dry_run_failures_count_although_it_uses_a_throwaway_database(isolated, net, tmp_path: Path):
    scratch = Storage(tmp_path / "dry.sqlite")
    net["script"] = [429] * 6
    with use_storage(scratch):  # as a dry run does
        for _ in range(2):
            with pytest.raises(SourceError):
                ArxivClient().search("all:agents", 10)
    scratch.conn.close()
    with pytest.raises(SourceError, match="paused"):  # a real run afterwards sees the pause
        ArxivClient().search("all:agents", 10)


def test_a_bad_request_does_not_count(isolated, net):
    net["script"] = [400, 400]
    for _ in range(2):
        with pytest.raises(SourceError):
            ArxivClient().search("all:agents", 10)
    assert CircuitBreaker("arxiv", 2, 1800)._state() == {}


def test_a_timeout_holds_the_service_for_every_later_request(isolated, monkeypatch):
    """Even when the last attempt times out and the call raises, the next request anywhere waits ~60 s."""
    sleeps: list[float] = []
    monkeypatch.setattr(http.time, "sleep", lambda s: sleeps.append(s))

    class C:
        def get(self, url, params=None, headers=None, timeout=None):
            raise httpx.ReadTimeout("slow")
    monkeypatch.setattr(http, "client", lambda: C())
    with pytest.raises(SourceError):
        http.get("https://export.arxiv.org/api/query", retries=0, limiter=RateLimiter("arxiv", 3.0),
                 wait_after_timeout=60.0)
    assert sleeps == []  # the failing call itself does not sleep
    waited = RateLimiter("arxiv", 3.0).acquire()  # another search, or another process
    assert 59.0 <= waited <= 60.0


def test_hold_never_shortens_a_longer_hold(isolated, monkeypatch):
    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    lim = RateLimiter("svc", 3.0)
    lim.hold(120)
    lim.hold(10)
    assert RateLimiter("svc", 3.0).acquire() >= 119


def test_breaker_never_reads_a_half_written_file(isolated):
    br = CircuitBreaker("svc", 1, 600)
    br.failure(SourceError("busy", status=429, overload=True))
    assert not list(br.path.parent.glob("svc.breaker.json.*.tmp"))  # written whole, then renamed into place
    with pytest.raises(SourceError, match="paused"):
        CircuitBreaker("svc", 1, 600).check()
