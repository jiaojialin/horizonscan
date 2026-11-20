"""Overload protection for API sources: backoff with jitter, Retry-After, shared rate limit,
circuit breaker and a per-run request cap (Semantic Scholar)."""
import time
from email.utils import format_datetime
from datetime import datetime, timedelta, timezone

import pytest

from horizonscan.ingestion import http
from horizonscan.ingestion.http import CircuitBreaker, RateLimiter, SourceError, backoff_delay, retry_after_seconds
from horizonscan.ingestion.sources import SemanticScholarClient


class Resp:
    def __init__(self, status, headers=None, body=None):
        self.status_code, self.headers, self._body = status, headers or {}, body or {}

    def json(self):
        return self._body


@pytest.fixture
def fake_net(monkeypatch):
    """Scripted responses and recorded sleeps; no network, no real waiting."""
    state = {"responses": [], "calls": 0, "sleeps": []}

    class C:
        def get(self, url, params=None, headers=None, **kw):
            state["calls"] += 1
            return state["responses"].pop(0)
    monkeypatch.setattr(http, "client", lambda: C())
    monkeypatch.setattr(http.time, "sleep", lambda s: state["sleeps"].append(s))
    return state


def test_backoff_grows_with_jitter_and_a_cap(cfg):
    for attempt in range(8):
        step = min(cfg["http"]["backoff_max_seconds"], cfg["http"]["backoff_base_seconds"] * 2 ** attempt)
        d = backoff_delay(attempt)
        assert step / 2 <= d <= step  # the minimum wait grows each retry
    assert len({round(backoff_delay(5), 6) for _ in range(20)}) > 1  # jittered, not identical


def test_retry_after_seconds_and_http_date():
    assert retry_after_seconds("7") == 7
    when = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=30), usegmt=True)
    assert 25 <= retry_after_seconds(when) <= 31
    assert retry_after_seconds("garbage") is None and retry_after_seconds(None) is None


def test_get_honours_retry_after_with_cap(fake_net, cfg):
    fake_net["responses"] = [Resp(429, {"retry-after": "5"}), Resp(503, {"retry-after": "100000"}), Resp(200)]
    assert http.get("https://api.example.org/x").status_code == 200
    assert fake_net["sleeps"] == [5.0, float(cfg["http"]["retry_after_max_seconds"])]


def test_get_does_not_retry_client_errors(fake_net):
    fake_net["responses"] = [Resp(404)]
    with pytest.raises(SourceError) as err:
        http.get("https://api.example.org/missing")
    assert fake_net["calls"] == 1 and err.value.status == 404 and not err.value.overload


def test_get_gives_up_and_marks_overload(fake_net, cfg):
    n = cfg["http"]["max_retries"] + 1
    fake_net["responses"] = [Resp(503)] * n
    with pytest.raises(SourceError) as err:
        http.get("https://api.example.org/busy")
    assert fake_net["calls"] == n and err.value.overload and len(fake_net["sleeps"]) == n - 1


def test_rate_limit_is_shared_between_instances(isolated):
    a, b = RateLimiter("svc", 0.3), RateLimiter("svc", 0.3)  # as two processes would hold
    start = time.time()
    a.acquire()
    b.acquire()
    a.acquire()
    assert time.time() - start >= 0.55


def test_circuit_breaker_opens_blocks_and_recovers(isolated, monkeypatch):
    br = CircuitBreaker("svc", threshold=3, cooldown_seconds=60)
    overload = SourceError("busy", status=503, overload=True)
    br.failure(SourceError("not found", status=404))  # does not count
    for _ in range(2):
        br.failure(overload)
    br.check()  # still closed
    br.failure(overload)
    with pytest.raises(SourceError, match="paused"):
        br.check()
    later = time.time() + 61
    monkeypatch.setattr(http.time, "time", lambda: later)
    br.check()  # cooldown over
    br.success()
    assert CircuitBreaker("svc", 3, 60)._state() == {} and not br.path.exists()


def test_semantic_scholar_breaker_persists_across_runs(fake_net, cfg, monkeypatch):
    monkeypatch.setattr(RateLimiter, "acquire", lambda self: 0.0)
    cfg["semantic_scholar"]["breaker_failures"] = 2
    cfg["http"]["max_retries"] = 0
    fake_net["responses"] = [Resp(429), Resp(429)]
    s2 = SemanticScholarClient()
    for _ in range(2):
        with pytest.raises(SourceError):
            s2.paper("x")
    calls = fake_net["calls"]
    with pytest.raises(SourceError, match="paused"):
        SemanticScholarClient().paper("y")  # a new run: no request is sent
    assert fake_net["calls"] == calls


def test_semantic_scholar_request_cap_and_partial_results(fake_net, cfg, monkeypatch):
    from helpers import approve, make_profile, window
    from horizonscan.ingestion.sources import HarvestContext

    monkeypatch.setattr(RateLimiter, "acquire", lambda self: 0.0)
    cfg["semantic_scholar"]["max_requests_per_run"] = 1
    paper = {"paperId": "p1", "title": "Shared memory for agents", "abstract": "a",
             "publicationDate": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "externalIds": {}}
    fake_net["responses"] = [Resp(200, body={"data": [paper]})]
    p = make_profile(sources=["semantic_scholar"])
    s, e = window()
    ctx = HarvestContext(profile=p, plan=approve(p), window_start=s, window_end=e, run_id="r")
    items = SemanticScholarClient().harvest(ctx)
    assert [i.item_id for i in items] == ["s2:p1"] and fake_net["calls"] == 1


def test_arxiv_requests_are_paced_and_its_retries_wait_longer(fake_net, cfg, monkeypatch):
    """arXiv allows one request every 3 s; every attempt (retries too) waits for that spacing, shared across runs,
    and 429s back off from 5 s instead of 2 s."""
    from horizonscan.ingestion.sources import ArxivClient

    acquired = []
    monkeypatch.setattr(RateLimiter, "acquire", lambda self: acquired.append((self.stamp.name, self.interval)) or 0.0)
    feed = b"<?xml version='1.0'?><feed xmlns='http://www.w3.org/2005/Atom'></feed>"
    ok = Resp(200)
    ok.content = feed
    fake_net["responses"] = [Resp(429), Resp(429), ok]
    assert ArxivClient().search("all:agents", 10) == []
    assert fake_net["calls"] == 3
    assert acquired == [("arxiv.last", 3.0)] * 3  # each attempt waits its turn
    first, second = fake_net["sleeps"]
    assert 2.5 <= first <= 5.0 and 5.0 <= second <= 10.0  # backoff base 5 s: about 5, then 10


def test_arxiv_title_lookups_share_the_same_pacing(fake_net, cfg, monkeypatch):
    from horizonscan.ingestion.sources import ArxivClient

    acquired = []
    monkeypatch.setattr(RateLimiter, "acquire", lambda self: acquired.append(self.stamp.name) or 0.0)
    ok = Resp(200)
    ok.content = b"<?xml version='1.0'?><feed xmlns='http://www.w3.org/2005/Atom'></feed>"
    fake_net["responses"] = [ok]
    assert ArxivClient().search_title("Shared memory for agents") is None
    assert acquired == ["arxiv.last"]
