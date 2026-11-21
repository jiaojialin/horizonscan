"""Evaluation page: a label click updates the results at once; the card says how many it shows of how many."""
from __future__ import annotations

import csv
import json

import pytest

from horizonscan import evaluation as ev
from horizonscan.web.pages import evaluation as page


@pytest.fixture
def res(monkeypatch, tmp_path):
    p = {"eval": tmp_path, "snapshot": tmp_path / "snap", "replay": tmp_path / "replay",
         "results": tmp_path / "results", "examples": tmp_path / "examples", "work": tmp_path / "work"}
    monkeypatch.setattr(ev, "paths", lambda: p)
    monkeypatch.setattr(page, "_paths", lambda: p)
    monkeypatch.setattr(page, "_running", lambda: False)
    p["results"].mkdir(parents=True)
    return p


def _claims(n):
    return [{"config": "B", "topic": "t", "claim_id": f"c{i}", "claim": f"claim {i}", "cited": f"k{i}",
             "cited_text": "text"} for i in range(n)]


def _results(rows):
    run = {"config": "B", "topic": "t", "run_id": "r", "status": "delivered", "llm_calls": 1, "tokens": 10,
           "seconds": 1, "claims": len(rows), "citations": len(rows), "valid_citations": len(rows),
           "escalated": False, "triggers": [], "claim_rows": rows, "branch_rows": []}
    return {"replay": True, "runs": [run], "faults": [],
            "manifest": {"built_at": "x", "window_start": "2026-10-22T00:00:00", "window_end": "2026-11-21T00:00:00",
                         "topics": {}}}


def test_label_card_says_how_many_it_shows(res):
    ev.write_label_files(_claims(12), [])  # 10 per digest go to the file
    text = str(page._label_view())
    assert "10 claims and 0 branches still need a label" in text and "Showing the next 5 of 10 claims" in text


def test_a_label_click_updates_the_results(res):
    rows = _claims(3)
    (res["results"] / "results.json").write_text(json.dumps(_results(rows)), encoding="utf-8")
    ev.write_label_files(rows, [])
    ev.refresh_summary()
    assert "pending labels" in (res["results"] / "summary.md").read_text()
    page._set_label("claims", "c0", "supported")
    out = page._summary_after_label()
    summary = (res["results"] / "summary.md").read_text()
    assert "100% (1/1)" in summary and "100% (1/1)" in str(out)
    with open(res["results"] / "claims_to_label.csv", newline="") as fh:  # label files are not rebuilt
        assert [r["label"] for r in csv.DictReader(fh)] == ["supported", "", ""]


def test_no_results_or_a_running_evaluation_leaves_the_results_alone(res, monkeypatch):
    assert page._summary_after_label() is page.no_update  # no results.json yet
    (res["results"] / "results.json").write_text(json.dumps(_results(_claims(1))), encoding="utf-8")
    monkeypatch.setattr(page, "_running", lambda: True)
    assert page._summary_after_label() is page.no_update


def test_recompute_says_when_the_snapshot_is_missing(res):
    assert "missing" in page._recompute_msg()
    res["snapshot"].mkdir()
    (res["snapshot"] / "horizonscan.sqlite").write_bytes(b"")
    assert page._recompute_msg() == "Results recomputed with the current labels."
