"""Tools page: look up a chunk by ID. And Escape closes the Evaluation page's chunk pop-up."""
from __future__ import annotations

from pathlib import Path

import pytest

from horizonscan import evaluation as ev
from horizonscan.schemas import Chunk, Item
from horizonscan.storage import Storage
from horizonscan.web.pages import tools

CHUNK = Chunk(chunk_id="arxiv:1#0", item_id="arxiv:1", text="The full chunk text.", section="abstract")
ITEM = Item(item_id="arxiv:1", source="arxiv", source_type="paper", url="https://arxiv.org/abs/1",
            title="A paper", authors=["Some Team"])


@pytest.fixture
def res(monkeypatch, tmp_path):
    p = {"eval": tmp_path, "snapshot": tmp_path / "snap", "replay": tmp_path / "replay",
         "results": tmp_path / "results", "examples": tmp_path / "examples", "work": tmp_path / "work"}
    monkeypatch.setattr(ev, "paths", lambda: p)
    monkeypatch.setattr(ev, "eval_topic_ids", lambda: ["alpha", "beta"])
    p["snapshot"].mkdir(parents=True)
    return p


def _db(path, chunks=(), items=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    st = Storage(path)
    for x in [*items, *chunks]:
        st.put(x)
    st.close()


def test_any_topic_searches_every_topics_workspace_then_the_snapshot(res):
    _db(res["work"] / "C-alpha-00000000" / "horizonscan.sqlite", items=[ITEM])
    _db(res["work"] / "C-beta-11111111" / "horizonscan.sqlite", chunks=[CHUNK], items=[ITEM])
    assert ev.find_chunk("arxiv:1#0")["found_in"] == "run workspace C-beta-11111111"
    _db(res["snapshot"] / "horizonscan.sqlite", chunks=[CHUNK.model_copy(update={"chunk_id": "arxiv:1#1"})])
    assert ev.find_chunk("arxiv:1#1")["found_in"] == "the snapshot"
    assert ev.find_chunk("arxiv:9#0") is None


def test_a_chosen_topic_looks_only_in_its_own_workspace_and_the_snapshot(res):
    _db(res["work"] / "C-beta-11111111" / "horizonscan.sqlite", chunks=[CHUNK])
    assert ev.find_chunk("arxiv:1#0", "alpha") is None and ev.find_chunk("arxiv:1#0", "beta") is not None


def test_the_page_shows_the_chunk_with_its_metadata_and_copy_buttons(res):
    _db(res["snapshot"] / "horizonscan.sqlite", chunks=[CHUNK], items=[ITEM])
    out = str(tools.lookup("  arxiv:1#0 ", ""))  # surrounding spaces from a paste are ignored
    assert "The full chunk text." in out and "Some Team" in out and "A paper" in out
    assert "Copy metadata and full text" in out and "tools-chunk-text" in out
    assert "neither any evaluation run workspace nor the snapshot" in str(tools.lookup("arxiv:9#0", ""))
    assert "neither topic alpha" in str(tools.lookup("arxiv:9#0", "alpha"))
    assert "Enter a chunk ID" in str(tools.lookup("", ""))


def test_the_tools_tab_is_in_the_sidebar_with_its_topics(res):
    from horizonscan.web import app as webapp

    assert ("/tools", "Tools", tools) in webapp.PAGES and webapp.PAGES[-1][1] == "Settings"
    layout = str(tools.layout())
    assert "Any topic" in layout and "'value': 'beta'" in layout


def test_look_up_runs_from_the_button_and_from_enter(res):
    found = {}

    class App:
        def callback(self, *a, **k):
            found["inputs"] = [x.component_id + "." + x.component_property for x in a if type(x).__name__ == "Input"]

            def deco(fn):
                found["fn"] = fn
                return fn
            return deco

    tools.register(App())
    assert found["inputs"] == ["tools-chunk-go.n_clicks", "tools-chunk-id.n_submit"]
    assert "Enter a chunk ID" in str(found["fn"](1, None, "", ""))


def test_escape_closes_the_chunk_pop_up_with_its_own_close_button():
    js = (Path(__file__).resolve().parents[1] / "src/horizonscan/web/assets/chunk_escape.js").read_text()
    assert "'Escape'" in js and "ev-chunk-close" in js and ".click()" in js
    assert "display === 'none'" in js  # does nothing while the pop-up is hidden
    assert "}, true);" in js  # capture phase, so a focused component can't swallow the key first


def test_any_topic_opens_the_snapshot_once(res, monkeypatch):
    _db(res["snapshot"] / "horizonscan.sqlite", chunks=[CHUNK])
    _db(res["work"] / "C-alpha-00000000" / "horizonscan.sqlite")
    _db(res["work"] / "C-beta-11111111" / "horizonscan.sqlite")
    opened = []
    real = ev.Storage

    def spy(path):
        opened.append(path)
        return real(path)
    monkeypatch.setattr(ev, "Storage", spy)
    assert ev.find_chunk("arxiv:1#0")["found_in"] == "the snapshot"
    assert opened.count(res["snapshot"] / "horizonscan.sqlite") == 1 and len(opened) == 3
