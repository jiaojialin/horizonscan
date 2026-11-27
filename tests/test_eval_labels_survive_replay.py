"""A replay reproduces the same claims and branches under new random IDs; their labels must follow."""
from __future__ import annotations

import pytest

from horizonscan import evaluation as ev


@pytest.fixture
def res(monkeypatch, tmp_path):
    p = {"eval": tmp_path, "snapshot": tmp_path / "snap", "replay": tmp_path / "replay",
         "results": tmp_path / "results", "examples": tmp_path / "examples", "work": tmp_path / "work"}
    monkeypatch.setattr(ev, "paths", lambda: p)
    return p


def claim(cid, text, cited="k1"):
    return {"config": "B", "topic": "t", "claim_id": cid, "claim": text, "cited": cited, "cited_text": "src"}


def branch(nid, summary, depth=1):
    return {"topic": "t", "node_id": nid, "depth": depth, "critic_total": 0.8, "status": "active", "summary": summary}


def labelled(path, key, labels):
    rows = ev.read_label_rows(path)
    for r in rows:
        r.update(labels.get(r[key], {}))
    ev.write_label_rows(path, rows)


def test_labels_follow_identical_content_under_new_ids(res):
    ev.write_label_files([claim("c1", "A"), claim("c2", "B"), claim("c3", "A", cited="k2")],
                         [branch("n1", "S1"), branch("n2", "S1", depth=2)])
    labelled(res["results"] / "claims_to_label.csv", "claim_id",
             {"c1": {"label": "supported", "note": "ok"}, "c3": {"label": "not_supported", "ai_label": "supported"}})
    labelled(res["results"] / "branches_to_label.csv", "node_id", {"n2": {"label": "bad"}})

    # The replay: same content, fresh IDs, and one claim whose text changed.
    ev.write_label_files([claim("x1", "A"), claim("x2", "B changed"), claim("x3", "A", cited="k2")],
                         [branch("m1", "S1"), branch("m2", "S1", depth=2)])
    claims = {r["claim_id"]: r for r in ev.read_label_rows(res["results"] / "claims_to_label.csv")}
    assert (claims["x1"]["label"], claims["x1"]["note"]) == ("supported", "ok")
    assert (claims["x3"]["label"], claims["x3"]["ai_label"]) == ("not_supported", "supported")  # cited set tells them apart
    assert claims["x2"]["label"] == ""  # changed text: no label carried
    branches = {r["node_id"]: r["label"] for r in ev.read_label_rows(res["results"] / "branches_to_label.csv")}
    assert branches == {"m1": "", "m2": "bad"}  # depth tells the two "S1" branches apart


def test_an_id_match_wins_and_is_not_reused_by_content(res):
    ev.write_label_files([claim("c1", "A"), claim("c2", "A")], [])
    labelled(res["results"] / "claims_to_label.csv", "claim_id", {"c1": {"label": "supported"}, "c2": {"label": "unclear"}})
    ev.write_label_files([claim("c2", "A"), claim("x9", "A")], [])
    claims = {r["claim_id"]: r["label"] for r in ev.read_label_rows(res["results"] / "claims_to_label.csv")}
    assert claims == {"c2": "unclear", "x9": "supported"}  # c2 by ID; x9 takes the remaining identical row
