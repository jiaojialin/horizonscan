"""Labelling: a claim's card shows every source it cites, each under its own ID."""
from __future__ import annotations

import json

import pytest

from horizonscan import evaluation as ev
from horizonscan.schemas import Chunk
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


def _chunk(cid, text):
    return Chunk(chunk_id=cid, item_id=cid.split("#")[0], text=text)


def test_every_cited_chunk_is_shown_under_its_id():
    chunks = {"a#0": _chunk("a#0", "Model A is a diffusion LM."), "b#0": _chunk("b#0", "Model B reads text.")}
    text = ev.cited_chunk_text(["a#0", "b#0", "c#0"], chunks.get)
    pieces = text.split(ev.CITED_SEP)
    assert pieces[0] == "a#0\nModel A is a diffusion LM." and pieces[1] == "b#0\nModel B reads text."
    assert pieces[2] == f"c#0\n{ev.NOT_IN_SNAPSHOT}"  # the default, for a refresh from the snapshot
    # The first chunk's text kept by older results stands in when that chunk is missing.
    assert ev.cited_chunk_text(["x#0"], chunks.get, "old first text") == "x#0\nold first text"


def _results(rows):
    run = {"config": "B", "topic": "t", "run_id": "r", "status": "delivered", "llm_calls": 1, "tokens": 10,
           "seconds": 1, "claims": len(rows), "citations": 2, "valid_citations": 2, "escalated": False,
           "triggers": [], "claim_rows": rows, "branch_rows": []}
    return {"replay": True, "runs": [run], "faults": [],
            "manifest": {"built_at": "x", "window_start": "2026-10-22T00:00:00", "window_end": "2026-11-21T00:00:00",
                         "topics": {}}}


def test_recompute_fills_every_chunk_for_older_results_and_keeps_labels(res):
    snap = Storage(res["snapshot"] / "horizonscan.sqlite")
    snap.put(_chunk("a#0", "Model A is a diffusion LM."))
    snap.put(_chunk("b#0", "Model B reads text."))
    snap.close()
    row = {"config": "B", "topic": "t", "claim_id": "k1", "claim": "Two models.", "cited": "a#0;b#0",
           "cited_text": "Model A is a diffusion LM."}  # older results: first chunk only, no ID line
    (res["results"] / "results.json").write_text(json.dumps(_results([row])), encoding="utf-8")
    ev.write_label_files([row], [])
    page._set_label("claims", "k1", "supported")
    ev.recompute_summary()
    saved = json.loads((res["results"] / "results.json").read_text())["runs"][0]["claim_rows"][0]["cited_text"]
    assert saved == "a#0\nModel A is a diffusion LM." + ev.CITED_SEP + "b#0\nModel B reads text."
    rows = page._rows("claims_to_label.csv", "claim_id")
    assert rows[0]["cited_text"] == saved and rows[0]["label"] == "supported"
    before = (res["results"] / "results.json").stat().st_mtime_ns
    ev.recompute_summary()  # already up to date: results.json is not rewritten
    assert (res["results"] / "results.json").stat().st_mtime_ns == before


def test_card_shows_one_block_per_source_and_counts_them():
    text = "a#0\nModel A." + ev.CITED_SEP + "b#0\nModel B."
    blocks = page._cited_sources(text)
    assert len(blocks) == 2 and "a#0" in str(blocks[0]) and "Model B." in str(blocks[1])
    assert page._cited_title({"config": "B", "cited": "a#0;b#0"}) == "Cited chunks (2)"
    assert page._cited_title({"config": "C", "cited": "a#0"}) == "Cited chunk"
    assert page._cited_title({"config": "A", "cited": "arxiv:1;arxiv:2"}) == "Cited items (2)"
    assert "not in the snapshot" in str(page._cited_sources(""))


def test_collect_marks_a_chunk_missing_from_the_run_as_likely_invented():
    text = ev.cited_chunk_text(["z#0"], {}.get, missing_note=ev.NOT_IN_RUN)
    assert text == f"z#0\n{ev.NOT_IN_RUN}" and "invented" in text


def test_every_source_keeps_its_piece_within_the_total():
    chunks = {f"k{i}#0": _chunk(f"k{i}#0", "x" * 5000) for i in range(8)}
    text = ev.cited_chunk_text(list(chunks), chunks.get)
    pieces = text.split(ev.CITED_SEP)
    assert len(pieces) == 8 and all(p.startswith(f"k{i}#0\n") for i, p in enumerate(pieces))
    assert len(text) <= ev.CITED_TOTAL_CHARS


def test_a_markdown_rule_inside_a_chunk_does_not_split_it():
    chunks = {"a#0": _chunk("a#0", "Intro\n\n---\n\nNext section"), "b#0": _chunk("b#0", "B")}
    blocks = page._cited_sources(ev.cited_chunk_text(["a#0", "b#0"], chunks.get))
    assert len(blocks) == 2 and "Next section" in str(blocks[0])


def test_recompute_rebuilds_truncated_a_text(res):
    from horizonscan.schemas import Item

    snap = Storage(res["snapshot"] / "horizonscan.sqlite")
    for i in (1, 2):
        snap.put(Item(item_id=f"arxiv:2610.0000{i}", source="arxiv", source_type="paper",
                      url=f"https://arxiv.org/abs/2610.0000{i}", title=f"Paper {i}", summary="y" * 1400))
    snap.close()
    row = {"config": "A", "topic": "t", "claim_id": "a1", "claim": "Two papers.",
           "cited": "arxiv:2610.00001;arxiv:2610.00002", "cited_text": "z" * 1500}  # cut by older results
    (res["results"] / "results.json").write_text(json.dumps(_results([row])), encoding="utf-8")
    ev.recompute_summary()
    saved = json.loads((res["results"] / "results.json").read_text())["runs"][0]["claim_rows"][0]["cited_text"]
    assert "Paper 1" in saved and "Paper 2" in saved
