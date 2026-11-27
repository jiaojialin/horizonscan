"""Critic calibration compares the Critic's own keep/reject decision with the label, not the beam's."""
from __future__ import annotations

import csv
import json

import pytest

from horizonscan import evaluation as ev

THR = 0.72
CONTRA = {"_critic": {"verdicts": [{"claim": "x", "verdict": "contradicted"}]}}


@pytest.mark.parametrize("row, kept", [
    ({"critic_total": 0.9, "status": "active"}, True),
    ({"critic_total": 0.9, "status": "pruned", "prune_reason": "outside the beam"}, True),  # the beam, not the Critic
    ({"critic_total": 0.7, "status": "pruned", "prune_reason": "score 0.70 below threshold 0.72"}, False),
    ({"critic_total": 0.9, "status": "pruned", "prune_reason": "cites unknown chunk IDs: ['z']"}, False),
    ({"critic_total": 0.9, "status": "pruned", "prune_reason": "contradicts its chunk: x"}, False),
    # Older rows have no prune_reason: rebuilt from the stored verdicts and score.
    ({"critic_total": 0.77, "status": "pruned", "content": CONTRA}, False),
    ({"critic_total": 0.70, "status": "pruned", "content": {}}, False),
    ({"critic_total": 0.89, "status": "pruned", "content": {"_critic": {"verdicts": []}}}, True),
])
def test_critic_kept(row, kept):
    assert ev.critic_kept(row, THR) is kept


def test_summary_counts_a_contradiction_prune_as_a_reject(monkeypatch, tmp_path):
    p = {"eval": tmp_path, "snapshot": tmp_path / "snap", "replay": tmp_path / "replay",
         "results": tmp_path / "results", "examples": tmp_path / "examples", "work": tmp_path / "work"}
    monkeypatch.setattr(ev, "paths", lambda: p)
    p["results"].mkdir(parents=True)
    branches = [  # good + contradicted (disagree), good + beam-dropped (agree), bad + kept (disagree)
        {"topic": "t", "node_id": "n1", "depth": 3, "critic_total": 0.77, "status": "pruned", "summary": "s", "content": CONTRA},
        {"topic": "t", "node_id": "n2", "depth": 1, "critic_total": 0.85, "status": "pruned", "summary": "s",
         "content": {}, "prune_reason": "outside the beam"},
        {"topic": "t", "node_id": "n3", "depth": 1, "critic_total": 0.92, "status": "active", "summary": "s", "content": {}},
    ]
    run = {"config": "C", "topic": "t", "run_id": "r", "status": "delivered", "llm_calls": 1, "tokens": 10,
           "seconds": 1, "claims": 0, "citations": 0, "valid_citations": 0, "escalated": False, "triggers": [],
           "claim_rows": [], "branch_rows": branches}
    results = {"replay": True, "runs": [run], "faults": [],
               "manifest": {"built_at": "x", "window_start": "2026-10-22T00:00:00",
                            "window_end": "2026-11-21T00:00:00", "topics": {}}}
    (p["results"] / "results.json").write_text(json.dumps(results), encoding="utf-8")
    ev.write_label_files([], branches)
    with open(p["results"] / "branches_to_label.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r, lbl in zip(rows, ["good", "good", "bad"]):
        r["label"] = lbl
    ev.write_label_rows(p["results"] / "branches_to_label.csv", rows)
    ev.refresh_summary()
    summary = (p["results"] / "summary.md").read_text()
    assert "keep/reject decision and the label: 33% (1/3)" in summary
    assert "the beam later dropped counts as kept" in summary
