"""A used-up Gemini quota stops at once with a plain explanation instead of retrying for nothing."""
from __future__ import annotations

import pytest

from horizonscan import embeddings as emb
from horizonscan.embeddings import EmbeddingQuotaError, quota_error, retry_delay_seconds

# The error Google returned to the user on 2026-11-18 (shortened), with its daily free-tier quota used up.
FREE_TIER_DAILY = (
    "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check "
    "your plan and billing details. * Quota exceeded for metric: generativelanguage.googleapis.com/"
    "embed_content_free_tier_requests, limit: 1000, model: gemini-embedding-1.0, description: Embed content "
    "requests per day limit exceeded on Free Tier. Please retry in 10h43m2.15s.', 'status': 'RESOURCE_EXHAUSTED', "
    "'details': [{'@type': 'type.googleapis.com/google.rpc.QuotaFailure', 'violations': [{'quotaMetric': "
    "'generativelanguage.googleapis.com/embed_content_free_tier_requests', 'quotaId': "
    "'EmbedContentRequestsPerDayPerUserPerProjectPerModel-FreeTier', 'quotaValue': '1000'}]}, "
    "{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '38582s'}]}}"
)
PER_MINUTE = ("429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'Quota exceeded for metric: "
              "embed_content_paid_tier_requests per minute', 'details': [{'@type': "
              "'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '7s'}]}}")


def test_free_tier_daily_quota_is_not_retried():
    assert retry_delay_seconds(FREE_TIER_DAILY) == 38582
    err = quota_error(FREE_TIER_DAILY)
    assert isinstance(err, EmbeddingQuotaError)
    text = str(err)
    assert "free-tier quota is used up (daily embedding requests)" in text
    assert "not on a paid plan" in text and "10 h 43 min" in text
    assert "https://aistudio.google.com/apikey" in text and "https://ai.dev/rate-limit" in text


def test_a_short_per_minute_limit_is_still_retried():
    assert quota_error(PER_MINUTE) is None and retry_delay_seconds(PER_MINUTE) == 7
    assert quota_error("503 UNAVAILABLE") is None


class _Client:
    def __init__(self, errors):
        self.errors, self.calls = list(errors), 0
        outer = self

        class Models:
            def embed_content(self, **kw):
                outer.calls += 1
                if outer.errors:
                    raise RuntimeError(outer.errors.pop(0))
                return type("R", (), {"embeddings": [type("E", (), {"values": [0.1, 0.2]})()]})()

        self.models = Models()


def _backend(errors):
    backend = emb.GeminiBackend.__new__(emb.GeminiBackend)
    backend.client = _Client(errors)
    backend._types = type("T", (), {"EmbedContentConfig": staticmethod(lambda **k: k)})
    return backend


def test_backend_stops_after_one_call_on_a_used_up_quota(monkeypatch):
    slept = []
    monkeypatch.setattr(emb.time, "sleep", slept.append)
    backend = _backend([FREE_TIER_DAILY])
    with pytest.raises(EmbeddingQuotaError, match="free-tier quota is used up"):
        backend(["a text"], "RETRIEVAL_DOCUMENT")
    assert backend.client.calls == 1 and slept == []  # no retries, no waiting


def test_backend_waits_as_asked_on_a_per_minute_limit(monkeypatch):
    slept = []
    monkeypatch.setattr(emb.time, "sleep", slept.append)
    backend = _backend([PER_MINUTE])
    assert backend(["a text"], "RETRIEVAL_DOCUMENT") == [[0.1, 0.2]]
    assert slept == [7.0] and backend.client.calls == 2


def test_a_run_that_hits_the_quota_fails_with_the_plain_message(keys, monkeypatch):
    from helpers import approve, clients, make_profile

    from horizonscan.ingestion.worker import Worker
    from horizonscan.pipeline import Pipeline
    from horizonscan.schemas import Alert
    from horizonscan.storage import get_storage
    from horizonscan.synthesis.mcp_server import LocalBranches
    from horizonscan.web.pages.runs import stage_timeline

    def used_up(texts, task):
        raise quota_error(FREE_TIER_DAILY)

    emb.set_embedder(emb.Embedder(mode="live", backend=used_up))
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", lambda self, item: item)
    p = make_profile()
    approve(p)
    run = Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                   notify=False).run(p)
    assert run.status == "failed"
    assert run.error.startswith("Gemini's free-tier quota is used up") and "Traceback" not in run.error
    alerts = [a.message for a in get_storage().find(Alert, run_id=run.run_id)]
    assert any("free-tier quota is used up" in m for m in alerts)
    failed = [n for n in stage_timeline(run) if n["state"] == "failed"]
    assert failed and "aistudio.google.com/apikey" in failed[0]["note"]
