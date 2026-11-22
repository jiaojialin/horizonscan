"""Labelling: each cited chunk is headed by its ID and its publisher, the name the writer saw with it."""
from __future__ import annotations

import json

import pytest

from horizonscan import evaluation as ev
from horizonscan.schemas import Chunk, Item
from horizonscan.storage import Storage
from horizonscan.web.pages import evaluation as page


@pytest.fixture
def res(monkeypatch, tmp_path):
    p = {"eval": tmp_path, "snapshot": tmp_path / "snap", "replay": tmp_path / "replay",
         "results": tmp_path / "results", "examples": tmp_path / "examples", "work": tmp_path / "work"}
    monkeypatch.setattr(ev, "paths", lambda: p)
    monkeypatch.setattr(page, "_paths", lambda: p)
    p["results"].mkdir(parents=True)
    p["snapshot"].mkdir(parents=True)
    return p


def _item(iid, authors):
    return Item(item_id=iid, source="arxiv", source_type="paper", url=f"https://x/{iid}", title=iid, authors=authors)


def _chunk(cid, text):
    return Chunk(chunk_id=cid, item_id=cid.split("#")[0], text=text)


def test_each_chunk_is_headed_by_id_and_publisher():
    items = {"a": _item("a", ["DiffuSpace Technical\nTeam", "Someone"]), "b": _item("b", [])}
    chunks = {"a#0": _chunk("a#0", "Clover text."), "b#0": _chunk("b#0", "B text.")}
    text = ev.cited_chunk_text(["a#0", "b#0"], chunks.get, get_publisher=ev.publisher_of(items.get))
    assert text.split(ev.CITED_SEP) == ["a#0 · DiffuSpace Technical Team\nClover text.", "b#0\nB text."]


def test_card_shows_the_publisher_in_the_bold_head():
    out = str(page._cited_sources("a#0 · DiffuSpace Technical Team\nClover text."))
    assert "B('a#0 · DiffuSpace Technical Team')" in out and "Clover text." in out


def _results(rows):
    run = {"config": "B", "topic": "t", "run_id": "r", "status": "delivered", "llm_calls": 1, "tokens": 1,
           "seconds": 1, "claims": len(rows), "citations": 1, "valid_citations": 1, "escalated": False,
           "triggers": [], "claim_rows": rows, "branch_rows": []}
    return {"replay": True, "runs": [run], "faults": [],
            "manifest": {"built_at": "x", "window_start": "2026-10-22", "window_end": "2026-11-21", "topics": {}}}


def test_recompute_adds_publishers_and_keeps_chunks_the_snapshot_lacks(res):
    snap = Storage(res["snapshot"] / "horizonscan.sqlite")
    snap.put(_item("a", ["DiffuSpace Technical Team"]))
    snap.put(_chunk("a#0", "Clover text."))
    snap.close()
    # Saved by an earlier version: IDs without publishers; f#0 came from a follow-up search (not in the snapshot).
    saved = "a#0\nClover text." + ev.CITED_SEP + "f#0\nFollow-up text."
    row = {"config": "C", "topic": "t", "claim_id": "k", "claim": "x", "cited": "a#0;f#0", "cited_text": saved}
    (res["results"] / "results.json").write_text(json.dumps(_results([row])), encoding="utf-8")
    ev.write_label_files([row], [])
    page._set_label("claims", "k", "supported", "kept")
    ev.recompute_summary()
    text = json.loads((res["results"] / "results.json").read_text())["runs"][0]["claim_rows"][0]["cited_text"]
    assert text == "a#0 · DiffuSpace Technical Team\nClover text." + ev.CITED_SEP + "f#0\nFollow-up text."
    row = page._rows("claims_to_label.csv", "claim_id")[0]
    assert (row["cited_text"], row["label"], row["note"]) == (text, "supported", "kept")
    before = (res["results"] / "results.json").stat().st_mtime_ns
    ev.recompute_summary()  # already up to date: results.json is not rewritten
    assert (res["results"] / "results.json").stat().st_mtime_ns == before


def test_a_refresh_keeps_the_runs_own_note_on_a_missing_chunk(res):
    saved = f"z#0\n{ev.NOT_IN_RUN}"  # the run itself had no such chunk: more precise than "not in the snapshot"
    assert ev.cited_chunk_text(["z#0"], lambda c: None, saved) == saved
    both = ev.cited_chunk_text(["z#0", "y#0"], lambda c: None, saved)  # y#0 has nothing saved
    assert both == saved + ev.CITED_SEP + f"y#0\n{ev.NOT_IN_SNAPSHOT}"
