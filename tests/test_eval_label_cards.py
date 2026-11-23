"""Evaluation page: claims and branches are labelled in separate cards, one item at a time, with navigation."""
from __future__ import annotations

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
    claims = [{"config": "B", "topic": "fm", "claim_id": f"c{i}", "claim": f"claim {i}", "cited": "k",
               "cited_text": "k\ntext"} for i in range(4)]
    branches = [{"topic": "fm", "node_id": f"n{i}", "depth": 1, "critic_total": 0.8, "status": "kept",
                 "summary": f"branch {i}"} for i in range(2)]
    ev.write_label_files(claims, branches)
    return p


def _labels():
    return {r["claim_id"]: (r["label"], r["note"]) for r in page._rows("claims_to_label.csv", "claim_id")}


def test_each_card_shows_one_item_with_its_position(res):
    claims, branches = str(page._card("claims")), str(page._card("branches"))
    assert "Claim 1 of 4" in claims and "0 labelled, 4 to go" in claims and "claim 0" in claims
    assert "claim 1" not in claims and "branch 0" not in claims
    assert "Branch 1 of 2" in branches and "branch 0" in branches and "claim 0" not in branches
    assert "fm · depth 1: outline" in branches  # the node's kind, not just its depth
    for text in ("« Previous", "Skip", "Next »", "Confirm", "RadioItems("):
        assert text in claims
    assert "seg-radio" not in claims  # plain radio buttons, not the segmented look


def test_previous_and_next_step_through_every_item_and_stop_at_the_ends(res):
    assert page._step("claims", None, "prev") == "c0"
    assert page._step("claims", "c0", "next") == "c1"
    assert page._step("claims", "c1", "prev") == "c0"
    assert page._step("claims", "c3", "next") == "c3"


def test_confirm_saves_label_and_note_then_moves_to_the_next_unlabelled(res):
    page._set_label("claims", "c1", "supported")
    assert page._step("claims", "c0", "confirm", "not_supported", "Overgeneralised: x") == "c2"  # c1 is done
    assert _labels()["c0"] == ("not_supported", "Overgeneralised: x")
    assert page._step("claims", "c0", "confirm") == "c0"  # no label picked: nothing saved, no move
    assert _labels()["c0"] == ("not_supported", "Overgeneralised: x")


def test_skip_saves_nothing_and_wraps_to_the_next_unlabelled(res):
    page._set_label("claims", "c0", "supported")
    assert page._step("claims", "c3", "skip") == "c1"  # wraps past the labelled c0
    assert _labels()["c3"] == ("", "")


def test_a_labelled_item_can_be_revisited_and_changed(res):
    page._step("claims", "c0", "confirm", "supported", "fine")
    card = str(page._card("claims", "c0"))
    assert "Your label: supported" in card and "Update label" in card and "value='fine'" in card
    assert "value='supported'" in card  # the radio shows the saved label
    page._step("claims", "c0", "confirm", "not_supported", "changed my mind")
    assert _labels()["c0"] == ("not_supported", "changed my mind")
    assert "1 labelled, 3 to go" in str(page._card("claims", "c0"))


def test_card_opens_on_the_first_unlabelled_and_after_the_last_stays_put(res):
    page._set_label("claims", "c0", "supported")
    assert "Claim 2 of 4" in str(page._card("claims"))
    for c in ("c1", "c2"):
        page._set_label("claims", c, "supported")
    assert page._step("claims", "c3", "confirm", "supported") == "c3"  # nothing left: stays on the last one
    assert "4 labelled, 0 to go" in str(page._card("claims", "c3"))


def test_no_label_files_yet(res):
    (res["results"] / "claims_to_label.csv").unlink()
    assert "No claims to label yet" in str(page._card("claims"))
    assert page._step("claims", None, "next") is None


def test_branch_card_hides_the_critic_score_until_asked(res):
    card = str(page._card("branches"))
    assert "Critic 0.80" not in card  # not in the chip any more
    assert "Summary('Critic score (show)'), Span('0.80 (the Critic keeps branches scoring 0.72 or more)')" in card
    assert "open=False" in card and "key='critic-n0'" in card  # starts closed on every branch


def test_a_branch_card_names_what_kind_of_node_it_is():
    assert [page._node_kind(d) for d in (1, "2", 3, "", None, 7)] == [
        "outline", "evidence mapping", "draft", "branch", "branch", "branch"]
