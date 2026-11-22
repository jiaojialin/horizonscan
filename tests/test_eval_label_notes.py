"""Evaluation page: an optional note saved with each label, kept on rebuild, listed under the results."""
from __future__ import annotations

import csv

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
    monkeypatch.setattr(ev, "get_config", lambda: type("C", (), {"tot": {"critic_threshold": 0.72}})())
    p["results"].mkdir(parents=True)
    return p


CLAIMS = [{"config": "B", "topic": "fm", "claim_id": "c1", "claim": "Five *compact* models [x](http://e)",
           "cited": "k1", "cited_text": "k1\ntext"},
          {"config": "C", "topic": "fm", "claim_id": "c2", "claim": "Another claim", "cited": "k2", "cited_text": "t"}]
BRANCHES = [{"topic": "fm", "node_id": "n1", "depth": 2, "critic_total": 0.8, "status": "kept", "summary": "s"}]


def _results():
    run = lambda cfg, rows, br: {"config": cfg, "topic": "fm", "run_id": cfg, "status": "delivered",  # noqa: E731
                                 "llm_calls": 1, "tokens": 1, "seconds": 1, "claims": 1, "citations": 1,
                                 "valid_citations": 1, "escalated": False, "triggers": [], "claim_rows": rows,
                                 "branch_rows": br}
    return {"replay": True, "faults": [], "runs": [run("B", CLAIMS[:1], []), run("C", CLAIMS[1:], BRANCHES)],
            "manifest": {"built_at": "x", "window_start": "2026-10-22", "window_end": "2026-11-21", "topics": {}}}


def _csv(res, name):
    with open(res["results"] / name, newline="", encoding="utf-8") as fh:
        return {r.get("claim_id") or r["node_id"]: r for r in csv.DictReader(fh)}


def test_note_is_saved_with_the_label_and_survives_a_rebuild(res):
    ev.write_label_files(CLAIMS, BRANCHES)
    page._set_label("claims", "c1", "not_supported", "  Axion and\nMedGuard not compact ")
    page._set_label("branches", "n1", "bad", "off topic")
    assert _csv(res, "claims_to_label.csv")["c1"]["note"] == "Axion and MedGuard not compact"
    ev.write_label_files(CLAIMS, BRANCHES)  # Recompute rebuilds the files
    rows = _csv(res, "claims_to_label.csv")
    assert (rows["c1"]["label"], rows["c1"]["note"]) == ("not_supported", "Axion and MedGuard not compact")
    assert rows["c2"]["note"] == ""
    assert _csv(res, "branches_to_label.csv")["n1"]["note"] == "off topic"


def test_older_label_file_without_a_note_column_gets_one(res):
    path = res["results"] / "claims_to_label.csv"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["config", "topic", "claim_id", "claim", "cited", "cited_text", "label"])
        w.writeheader()
        w.writerow({k: v for k, v in CLAIMS[0].items()} | {"label": ""})
    page._set_label("claims", "c1", "supported", "fine")
    assert _csv(res, "claims_to_label.csv")["c1"]["note"] == "fine"


def test_summary_lists_notes_by_configuration_as_plain_text(res):
    ev.write_label_files(CLAIMS, BRANCHES)
    page._set_label("claims", "c1", "not_supported", "overstates <b>2</b> of 5")
    page._set_label("branches", "n1", "bad", "off topic")
    text = ev.summarise(_results())
    notes = text.split("## Labeller notes", 1)[1]
    assert "### B. RAG, single pass" in notes and "### C." not in notes
    assert "not_supported: Five \\*compact\\* models \\[x\\](http://e) — overstates \\<b\\>2\\</b\\> of 5" in notes
    assert "### Branches (C)" in notes and "Critic 0.80 · bad — off topic" in notes


def test_no_notes_no_section(res):
    ev.write_label_files(CLAIMS, BRANCHES)
    page._set_label("claims", "c1", "supported", "")
    assert "Labeller notes" not in ev.summarise(_results())


def test_summary_keeps_each_note_on_one_list_line(res):
    claims = [dict(CLAIMS[0], claim="Line one\n\n---\n~~struck~~ line")]
    ev.write_label_files(claims, [])
    page._set_label("claims", "c1", "not_supported", "n")
    results = _results()
    results["runs"][0]["claim_rows"] = claims
    assert "Line one --- \\~\\~struck\\~\\~ line — n" in ev.summarise(results)


def test_a_noted_unlabelled_row_past_the_sample_survives_recompute(res):
    claims = [{"config": "B", "topic": "fm", "claim_id": f"c{i}", "claim": f"claim {i}", "cited": "k",
               "cited_text": "t"} for i in range(12)]
    ev.write_label_files(claims, [])
    page._set_label("claims", "c9", "", "keep me")  # a note typed, label cleared
    claims.insert(0, dict(claims[0], claim_id="new"))  # c9 is now 11th, past the 10-per-digest sample
    ev.write_label_files(claims, [])
    assert _csv(res, "claims_to_label.csv")["c9"]["note"] == "keep me"
