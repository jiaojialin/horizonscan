"""Artificial Analysis V2 language-models endpoint (the legacy /api/v2/data/* answers 410 since 2026-11-04)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from helpers import make_profile

from horizonscan.ingestion import leaderboards
from horizonscan.ingestion.leaderboards import ArtificialAnalysisClient
from horizonscan.ingestion.sources import HarvestContext
from horizonscan.retrieval.search_plan import make_plan
from horizonscan.storage import get_storage


def _model(slug, idx, released, inp=1.0, out=4.0, v3=60.0):
    return {"id": slug, "name": slug.upper(), "slug": slug, "release_date": released,
            "model_creator": {"id": "c", "name": "Lab"},
            "evaluations": {"artificial_analysis_intelligence_index": idx, "artificial_analysis_coding_index": None},
            "pricing": {"price_1m_input_tokens": inp, "price_1m_output_tokens": out},
            "performance": {"median_output_tokens_per_second": 80.0},
            "performance_v3": {"mean_output_tokens_per_second": v3}}


def test_reads_the_v2_free_endpoint_with_pages(monkeypatch):
    monkeypatch.setenv("ARTIFICIAL_ANALYSIS_API_KEY", "aa-test-key-0000")  # gitleaks:allow (fake)
    recent = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d")
    pages = {1: {"tier": "free", "pagination": {"page": 1, "page_size": 2, "total_pages": 2, "has_more": True},
                 "data": [_model("alpha", 70.0, recent), _model("beta", 55.0, "2025-01-01", v3=None)]},
             2: {"tier": "free", "pagination": {"page": 2, "page_size": 2, "total_pages": 2, "has_more": False},
                 "data": [_model("gamma", None, "2025-02-01")]}}
    calls = []

    def fake_get_json(url, params=None, headers=None, retries=None):
        calls.append((url, params, headers))
        return pages[params["page"]]

    monkeypatch.setattr(leaderboards, "get_json", fake_get_json)
    p = make_profile(sources=["artificial_analysis"])
    now = datetime.now(timezone.utc)
    ctx = HarvestContext(profile=p, plan=make_plan(p, use_llm=False), window_start=now - timedelta(days=30),
                         window_end=now, run_id="r1", storage=get_storage(), fetcher=None, max_items=40)
    [item] = ArtificialAnalysisClient().harvest(ctx)

    assert [c[0] for c in calls] == ["https://artificialanalysis.ai/api/v2/language/models/free"] * 2
    assert calls[0][2] == {"x-api-key": "aa-test-key-0000"}  # gitleaks:allow (fake)
    text = "\n".join(body for _, body in item.sections)
    assert "rank 1: ALPHA (Lab), Intelligence Index 70.0, $1.75 per 1M tokens (blended 3:1), 60 output tokens/s" in text
    assert "BETA" in text and "80 output tokens/s" in text  # performance_v3 missing: falls back to v1
    assert "GAMMA" not in text  # no Intelligence Index: not ranked
    assert "Models released in the window" in text and "Artificial Analysis" in item.summary


def test_blended_price_prefers_the_pro_field():
    assert ArtificialAnalysisClient.blended_price({"price_1m_blended_3_to_1": 2.15, "price_1m_input_tokens": 9,
                                                   "price_1m_output_tokens": 9}) == 2.15
    assert ArtificialAnalysisClient.blended_price({"price_1m_input_tokens": 2}) is None


def test_gone_endpoints_say_so(monkeypatch):
    import httpx

    from horizonscan.ingestion import http

    class Resp:
        status_code = 410
        headers = {}

    monkeypatch.setattr(http, "client", lambda: type("C", (), {"get": lambda self, *a, **k: Resp()})())
    try:
        http.get("https://example.org/api/old", retries=0)
    except http.SourceError as exc:
        assert "Gone" in str(exc) and "needs an update" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected SourceError")
    assert httpx  # imported for the client type
