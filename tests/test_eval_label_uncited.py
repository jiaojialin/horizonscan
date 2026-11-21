"""Labelling: uncited statements are not labelled but counted; A's citations show the snapshot item they name."""
from __future__ import annotations

import csv
import json

import pytest

from horizonscan import evaluation as ev
from horizonscan.schemas import Item
from horizonscan.storage import Storage


@pytest.fixture
def res(monkeypatch, tmp_path):
    p = {"eval": tmp_path, "snapshot": tmp_path / "snap", "replay": tmp_path / "replay",
         "results": tmp_path / "results", "examples": tmp_path / "examples", "work": tmp_path / "work"}
    monkeypatch.setattr(ev, "paths", lambda: p)
    return p


def _row(config, n, cited="", text="", topic="t"):
    return {"config": config, "topic": topic, "claim_id": f"{config}{n}", "claim": f"claim {n}", "cited": cited,
            "cited_text": text}


def _read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_uncited_claims_are_not_queued_for_labels(res):
    rows = [_row("A", 1), _row("A", 2), _row("B", 1, "c1", "chunk text"), _row("B", 2)]
    ev.write_label_files(rows, [])
    assert [r["claim_id"] for r in _read(res["results"] / "claims_to_label.csv")] == ["B1"]


def test_a_labelled_claim_past_the_sample_is_kept(res):
    rows = [_row("B", i, f"c{i}", "x") for i in range(12)]
    ev.write_label_files(rows, [])
    path = res["results"] / "claims_to_label.csv"
    assert len(_read(path)) == 10
    kept = _read(path)
    kept[9]["label"] = "supported"  # B9, the last one in the sample
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(kept[0]))
        w.writeheader()
        w.writerows(kept)
    rows.insert(0, _row("B", 99, "c99", "x"))  # pushes B9 to 11th place
    ev.write_label_files(rows, [])
    again = {r["claim_id"]: r["label"] for r in _read(path)}
    assert again["B9"] == "supported" and len(again) == 11 and "B10" not in again


def test_a_citation_resolves_to_the_snapshot_item():
    item = Item(item_id="arxiv:2610.00001", source="arxiv", source_type="paper", url="https://arxiv.org/abs/2610.00001",
                title="A paper", summary="It shows X.")
    items, urls = {item.item_id: item}, {item.url: item.item_id}
    assert "A paper" in ev.cited_item_text(["arxiv:2610.00001"], items, urls)
    assert "It shows X." in ev.cited_item_text(["https://arxiv.org/abs/2610.00001/"], items, urls)
    assert "No cited ID (arxiv:9999.99999) matches" in ev.cited_item_text(["arxiv:9999.99999"], items, urls)
    # A later ID that matches is shown, and the missing one is named, not "nothing supports this claim".
    both = ev.cited_item_text(["arxiv:9999.99999", "arxiv:2610.00001"], items, urls)
    assert "A paper" in both and "Not in the snapshot (likely invented): arxiv:9999.99999" in both
    assert "nothing supports" not in both


def _results(claim_rows):
    run = {"config": "A", "topic": "t", "run_id": "r", "status": "delivered", "llm_calls": 1, "tokens": 10,
           "seconds": 1, "claims": len(claim_rows), "citations": 0, "valid_citations": 0, "escalated": False,
           "triggers": [], "claim_rows": claim_rows, "branch_rows": []}
    return {"replay": True, "runs": [run], "faults": [],
            "manifest": {"built_at": "x", "window_start": "2026-10-22T00:00:00", "window_end": "2026-11-21T00:00:00",
                         "topics": {}}}


def test_summary_counts_uncited_and_says_na_without_cited_claims(res):
    text = ev.summarise(_results([_row("A", 1), _row("A", 2)]))
    line = next(x for x in text.splitlines() if x.startswith("| A."))
    assert "n/a (0 cited claims)" in line and "| 2 |" in line and "pending labels" not in line
    assert "## Comparison of configurations (averages over 1 topic)" in text


def test_recompute_fills_a_cited_text_from_the_snapshot_and_keeps_labels(res):
    res["snapshot"].mkdir(parents=True)
    snap = Storage(res["snapshot"] / "horizonscan.sqlite")
    snap.put(Item(item_id="arxiv:2610.00001", source="arxiv", source_type="paper",
                  url="https://arxiv.org/abs/2610.00001", title="A paper", summary="It shows X."))
    snap.close()
    res["results"].mkdir(parents=True)
    rows = [_row("A", 1, "arxiv:2610.00001"), _row("A", 2)]
    (res["results"] / "results.json").write_text(json.dumps(_results(rows)), encoding="utf-8")
    with open(res["results"] / "claims_to_label.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["config", "topic", "claim_id", "claim", "cited", "cited_text", "label"])
        w.writeheader()
        w.writerow({**_row("A", 1, "arxiv:2610.00001"), "label": "supported"})
        w.writerow({**_row("A", 2), "label": "not_supported"})
    text = ev.recompute_summary()
    out = _read(res["results"] / "claims_to_label.csv")
    assert [(r["claim_id"], r["label"]) for r in out] == [("A1", "supported")]
    assert "A paper" in out[0]["cited_text"]
    line = next(x for x in text.splitlines() if x.startswith("| A."))
    assert "100% (1/1)" in line and "| 1 |" in line  # A2 is uncited: not in groundedness, counted as uncited


def test_recompute_rewrites_results_json_only_when_a_text_changed(res):
    res["results"].mkdir(parents=True)
    path = res["results"] / "results.json"
    path.write_text(json.dumps(_results([_row("A", 1)])), encoding="utf-8")
    before = path.stat().st_mtime_ns
    ev.recompute_summary()
    assert path.stat().st_mtime_ns == before
