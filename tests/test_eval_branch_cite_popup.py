"""Branch card citations are links: clicking one opens the chunk's full text and metadata in a pop-up."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from horizonscan import evaluation as ev
from horizonscan.schemas import Chunk, Item
from horizonscan.storage import Storage
from horizonscan.web.pages import evaluation as page

OUTLINE = {"angle": "Papers, then leaderboards", "not_covered": [], "sections": [
    {"theme_id": "t0", "heading": "Leaderboards",
     "points": [{"text": "GPT moved up.", "chunk_ids": ["arena:text@2026-11-19#5"]},
                {"text": "Same chunk again.", "chunk_ids": ["arena:text@2026-11-19#5", "arxiv:1#0"]}]}]}


@pytest.fixture
def res(monkeypatch, tmp_path):
    p = {"eval": tmp_path, "snapshot": tmp_path / "snap", "replay": tmp_path / "replay",
         "results": tmp_path / "results", "examples": tmp_path / "examples", "work": tmp_path / "work"}
    monkeypatch.setattr(ev, "paths", lambda: p)
    monkeypatch.setattr(page, "_paths", lambda: p)
    monkeypatch.setattr(page, "_running", lambda: False)
    p["results"].mkdir(parents=True)
    p["snapshot"].mkdir(parents=True)
    return p


def _db(path, chunks=(), items=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    st = Storage(path)
    for x in [*items, *chunks]:
        st.put(x)
    st.close()


ITEM = Item(item_id="arena:text@2026-11-19", source="lmarena", source_type="leaderboard",
            url="https://lmarena.ai/leaderboard/text", title="Arena text leaderboard", authors=["LMArena"],
            published_at=datetime(2026, 11, 19, tzinfo=timezone.utc))
CHUNK = Chunk(chunk_id="arena:text@2026-11-19#5", item_id="arena:text@2026-11-19", section="body",
              text="In category 'coding', GPT-6.1 Sol (Max) moved from rank 54.0 to rank 40.0.")


def test_a_chunk_from_the_run_workspace_comes_with_its_publisher_from_the_snapshot(res):
    _db(res["work"] / "C-fm-abcd1234" / "horizonscan.sqlite", chunks=[CHUNK])
    _db(res["snapshot"] / "horizonscan.sqlite", items=[ITEM])
    d = ev.chunk_details("arena:text@2026-11-19#5", "fm")
    assert d["text"].endswith("rank 40.0.") and d["publisher"] == "LMArena" and d["published"] == "2026-11-19"
    assert d["url"] == "https://lmarena.ai/leaderboard/text" and d["found_in"] == "run workspace C-fm-abcd1234"


def test_the_snapshot_is_the_fallback_and_another_topics_workspace_is_not_used(res):
    _db(res["work"] / "C-other-1234abcd" / "horizonscan.sqlite",
        chunks=[CHUNK.model_copy(update={"text": "wrong topic"})])
    _db(res["snapshot"] / "horizonscan.sqlite", chunks=[CHUNK], items=[ITEM])
    d = ev.chunk_details("arena:text@2026-11-19#5", "fm")
    assert d["text"].startswith("In category 'coding'") and d["found_in"] == "the snapshot"
    assert ev.chunk_details("arxiv:missing#0", "fm") is None


def _card_with_links(res):
    row = {"topic": "fm", "node_id": "n1", "depth": 1, "critic_total": 0.8, "status": "active",
           "summary": "s", "content": OUTLINE, "parent_id": None}
    runs = [{"config": "C", "topic": "fm", "run_id": "r", "claim_rows": [], "branch_rows": [row]}]
    (res["results"] / "results.json").write_text(json.dumps({"runs": runs}), encoding="utf-8")
    ev.write_label_files([], [row])
    return page._card("branches")


def _links(component):
    out = []

    def walk(c):
        if isinstance(c, (list, tuple)):
            for x in c:
                walk(x)
        elif hasattr(c, "children"):
            if isinstance(getattr(c, "id", None), dict) and c.id.get("type") == "cite":
                out.append(c)
            walk(c.children)
    walk(component)
    return out


def test_each_citation_is_its_own_link_even_when_a_chunk_is_cited_twice(res):
    links = _links(_card_with_links(res))
    assert [x.children for x in links] == ["arena:text@2026-11-19#5", "arena:text@2026-11-19#5", "arxiv:1#0"]
    assert all(x.id["topic"] == "fm" for x in links)
    assert len({x.id["k"] for x in links}) == 3  # Dash needs every component ID to be unique


def _callbacks():
    found = {}

    class App:
        def callback(self, *a, **k):
            def deco(fn):
                found[fn.__name__] = fn
                return fn
            return deco

    page.register(App())
    return found["show_chunk"]


def _click(monkeypatch, triggered_id, value=1):
    monkeypatch.setattr(page, "ctx", type("Ctx", (), {"triggered_id": triggered_id,
                                                       "triggered": [{"value": value}]})())


def test_clicking_a_link_opens_the_chunk_and_close_hides_it(res, monkeypatch):
    _db(res["snapshot"] / "horizonscan.sqlite", chunks=[CHUNK], items=[ITEM])
    show = _callbacks()
    _click(monkeypatch, {"type": "cite", "cid": "arena:text@2026-11-19#5", "topic": "fm", "k": 7})
    style, body = show([1], None)
    text = str(body)
    assert style == {} and "rank 54.0 to rank 40.0" in text and "LMArena" in text and "Arena text leaderboard" in text
    _click(monkeypatch, "ev-chunk-close")
    assert show([1], 1)[0] == {"display": "none"}


def test_links_drawn_by_a_redraw_do_not_open_the_panel(res, monkeypatch):
    show = _callbacks()
    _click(monkeypatch, {"type": "cite", "cid": "x#0", "topic": "fm", "k": 8}, value=None)
    assert show([None], None) == (page.no_update, page.no_update)


def test_a_chunk_neither_store_has_says_so_and_a_non_web_url_is_not_a_link(res):
    assert "neither" in str(page._chunk_panel("arxiv:missing#0", "fm"))
    _db(res["snapshot"] / "horizonscan.sqlite", chunks=[CHUNK.model_copy(update={"url": "javascript:alert(1)"})],
        items=[ITEM.model_copy(update={"url": "javascript:alert(1)"})])
    assert "href" not in str(page._chunk_panel("arena:text@2026-11-19#5", "fm"))


def test_the_topic_is_matched_literally_never_as_a_glob_or_a_path(res):
    _db(res["work"] / "C-fm-abcd1234" / "horizonscan.sqlite", chunks=[CHUNK.model_copy(update={"text": "fm run"})])
    _db(res["work"] / "C-fm-agents-abcd1234" / "horizonscan.sqlite",
        chunks=[CHUNK.model_copy(update={"text": "another topic"})])
    outside = res["eval"] / "C-x-abcd1234" / "horizonscan.sqlite"  # beside the work folder, not in it
    _db(outside, chunks=[CHUNK.model_copy(update={"text": "outside"})])
    assert ev._topic_workspaces("fm") == [res["work"] / "C-fm-abcd1234" / "horizonscan.sqlite"]
    for bad in ("*", "f*", "fm-agents/../..", "../C-x", None, 3):
        assert all("C-fm-agents" not in str(p) and p != outside for p in ev._topic_workspaces(bad))
    assert ev._topic_workspaces("*") == [] and ev._topic_workspaces("../C-x") == []
    assert ev.chunk_details("arena:text@2026-11-19#5", "*") is None


def test_the_newest_workspace_of_a_topic_comes_first(res):
    import os
    old, new = (res["work"] / f"C-fm-{s}" / "horizonscan.sqlite" for s in ("00000000", "ffffffff"))
    _db(old, chunks=[CHUNK.model_copy(update={"text": "old"})])
    _db(new, chunks=[CHUNK.model_copy(update={"text": "new"})])
    os.utime(new, (1, 1))  # the "ffff" folder sorts last by name but is made the older one here
    assert ev.chunk_details("arena:text@2026-11-19#5", "fm")["text"] == "old"


def test_a_click_id_with_the_wrong_shape_is_ignored(res, monkeypatch):
    show = _callbacks()
    _click(monkeypatch, {"type": "cite", "cid": ["x"], "topic": {"a": 1}, "k": 9})
    assert show([1], None) == (page.no_update, page.no_update)


def test_the_pop_up_has_a_copy_button_for_the_full_text(res):
    from dash import dcc

    _db(res["snapshot"] / "horizonscan.sqlite", chunks=[CHUNK], items=[ITEM])
    panel = page._chunk_panel("arena:text@2026-11-19#5", "fm")
    found = {}

    def walk(c):
        if isinstance(c, (list, tuple)):
            for x in c:
                walk(x)
        elif hasattr(c, "children"):
            found.setdefault(type(c).__name__, []).append(c)
            walk(c.children)
    walk(panel)
    clip, = [c for c in found["Clipboard"] if getattr(c, "target_id", None)]  # the full-text button; the other copies everything
    text = next(x for x in found["Pre"] if getattr(x, "id", None) == clip.target_id)
    assert isinstance(clip, dcc.Clipboard) and text.children == CHUNK.text  # copies exactly the full text


def test_the_copy_everything_button_holds_the_id_metadata_and_full_text(res):
    _db(res["snapshot"] / "horizonscan.sqlite", chunks=[CHUNK], items=[ITEM])
    panel = page._chunk_panel("arena:text@2026-11-19#5", "fm")
    clips = []

    def walk(c):
        if isinstance(c, (list, tuple)):
            for x in c:
                walk(x)
        elif hasattr(c, "children"):
            if type(c).__name__ == "Clipboard":
                clips.append(c)
            walk(c.children)
    walk(panel)
    everything = clips[0]  # the first button, at the top of the pop-up
    assert everything.children == "Copy metadata and full text"
    assert everything.content == ("arena:text@2026-11-19#5\nTitle: Arena text leaderboard\nPublisher: LMArena\n"
                                  "Source: lmarena\nType: leaderboard\nSection: body\nPublished: 2026-11-19\n"
                                  "Item: arena:text@2026-11-19\nURL: https://lmarena.ai/leaderboard/text\n"
                                  "Found in: the snapshot\n\nFull text:\n" + CHUNK.text)
