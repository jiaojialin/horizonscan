"""OpenReview notes may list authors as {"fullname": ..., "username": ...} dicts; that must not fail the source."""
from __future__ import annotations

import sys
import types
from datetime import datetime, timedelta, timezone

from helpers import make_profile

from horizonscan.ingestion.sources import HarvestContext, OpenReviewClient, _openreview_authors
from horizonscan.retrieval.search_plan import make_plan
from horizonscan.storage import get_storage


def _note(nid, authors, title="A paper on agents"):
    ms = int((datetime.now(timezone.utc) - timedelta(days=2)).timestamp() * 1000)
    return types.SimpleNamespace(id=nid, forum=nid, cdate=ms, pdate=None,
                                 content={"title": {"value": title}, "abstract": {"value": "about agents"},
                                          "authors": {"value": authors}})


def test_author_names_from_strings_and_dicts():
    assert _openreview_authors(["A. Smith", "B. Jones"]) == ["A. Smith", "B. Jones"]
    assert _openreview_authors([{"fullname": "M. Yurrita", "username": "~M_Yurrita1"},
                                {"username": "~X_Y1"}, {}, None, ""]) == ["M. Yurrita", "~X_Y1"]
    assert _openreview_authors("Solo Author") == ["Solo Author"]
    assert _openreview_authors(None) == []
    assert len(_openreview_authors([f"a{i}" for i in range(50)])) == 20


def test_harvest_keeps_notes_with_dict_authors(monkeypatch):
    notes = [_note("n1", [{"fullname": "M. Yurrita Semperena", "username": "~M_Yurrita_Semperena1"}, "B. Jones"]),
             _note("n2", ["C. Lee"], title={"not": "a string"})]

    class FakeOR:
        def __init__(self, baseurl):
            pass

        def search_notes(self, **kw):
            return notes

    monkeypatch.setitem(sys.modules, "openreview", types.SimpleNamespace(api=types.SimpleNamespace(OpenReviewClient=FakeOR)))
    p = make_profile(sources=["openreview"])
    now = datetime.now(timezone.utc)
    ctx = HarvestContext(profile=p, plan=make_plan(p, use_llm=False), window_start=now - timedelta(days=30),
                         window_end=now, run_id="r1", storage=get_storage(), fetcher=None, max_items=40)
    items = {i.item_id: i for i in OpenReviewClient().harvest(ctx)}
    assert items["openreview:n1"].authors == ["M. Yurrita Semperena", "B. Jones"]
