"""Branch card: the whole branch with each point's cited chunk IDs, also for results saved before this change."""
from __future__ import annotations

import json

import pytest

from horizonscan import evaluation as ev
from horizonscan.schemas import Branch
from horizonscan.storage import Storage
from horizonscan.web.pages import evaluation as page

OUTLINE = {"angle": "By lab", "sections": [
    {"theme_id": f"t{i}", "heading": f"Heading {i}",
     "points": [{"text": f"Point {i}.{j}", "chunk_ids": [f"arxiv:{i}{j}#0"]} for j in range(5)]}
    for i in range(6)], "not_covered": ["Nothing on robotics"]}
DRAFT = {"no_supported_finding": False, "executive_summary": [{"text": "Summary one.", "chunk_ids": ["a#0"]}],
         "themes": [{"theme_id": "t0", "summary": "Theme line."}],
         "bullets": [{"theme_id": "t0", "text": "Bullet one.", "chunk_ids": ["a#0", "b#1"]},
                     {"theme_id": "t0", "text": "Bullet two.", "chunk_ids": []}],
         "technology_map": [{"name": "Clover", "kind": "model", "chunk_ids": ["a#0"]}], "not_covered": []}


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


def _row(node_id, depth, content=None):
    row = {"topic": "fm", "node_id": node_id, "depth": depth, "critic_total": 0.8, "status": "active",
           "summary": "short summary"}
    return row | ({"content": content} if content is not None else {})


def _cited(component) -> list[str]:
    """The chunk IDs of every citation link on a card, in order."""
    out = []

    def walk(c):
        if isinstance(c, (list, tuple)):
            for x in c:
                walk(x)
        elif hasattr(c, "children"):
            cid = getattr(c, "id", None)
            if isinstance(cid, dict) and cid.get("type") == "cite":
                out.append(cid["cid"])
            walk(c.children)
    walk(component)
    return out


def _save(res, rows):
    results = {"replay": True, "faults": [], "manifest": {"built_at": "x", "window_start": "2026-10-22",
                                                          "window_end": "2026-11-21", "topics": {}},
               "runs": [{"config": "C", "topic": "fm", "run_id": "r", "status": "delivered", "llm_calls": 1,
                         "tokens": 1, "seconds": 1, "claims": 0, "citations": 0, "valid_citations": 0,
                         "escalated": False, "triggers": [], "claim_rows": [], "branch_rows": rows}]}
    (res["results"] / "results.json").write_text(json.dumps(results), encoding="utf-8")


def test_the_csv_summary_keeps_every_section_and_point():
    text = ev._branch_summary(OUTLINE)
    assert "Heading 5" in text and "Point 5.4" in text  # no longer cut at 4 sections x 3 points or 1500 chars
    assert "Bullet two." in ev._branch_summary(DRAFT)


def test_card_shows_every_point_with_its_cited_ids(res):
    _save(res, [_row("n1", 1, OUTLINE)])
    ev.write_label_files([], [_row("n1", 1, OUTLINE)])
    cards = page._card("branches")
    card = str(cards)
    assert "Angle: " in card and "By lab" in card and "Heading 5" in card and "Point 5.4" in card
    assert "arxiv:54#0" in _cited(cards) and "Nothing on robotics" in card


def test_a_draft_shows_summary_bullets_and_a_missing_citation(res):
    _save(res, [_row("n3", 3, DRAFT)])
    ev.write_label_files([], [_row("n3", 3, DRAFT)])
    cards = page._card("branches")
    card = str(cards)
    assert "Summary one." in card and "[no citation]" in card and "Clover (model)" in card
    assert _cited(cards)[:3] == ["a#0", "a#0", "b#1"]  # the summary's chunk, then the first bullet's two


def test_older_results_point_to_recompute_and_recompute_fills_the_content_keeping_labels(res):
    _save(res, [_row("n1", 1)])
    ev.write_label_files([], [_row("n1", 1)])
    page._set_label("branches", "n1", "bad", "misses #1s")
    assert "click Recompute" in str(page._card("branches"))
    db = res["work"] / "C-fm-abcd1234" / "horizonscan.sqlite"
    db.parent.mkdir(parents=True)
    st = Storage(db)
    st.put(Branch(node_id="n1", run_id="r", depth=1, content=OUTLINE, total_score=0.8))
    st.close()
    ev.recompute_summary()
    saved = json.loads((res["results"] / "results.json").read_text())["runs"][0]["branch_rows"][0]
    assert saved["content"]["angle"] == "By lab" and "Point 5.4" in saved["summary"]
    cards = page._card("branches")
    assert "arxiv:54#0" in _cited(cards) and "click Recompute" not in str(cards)
    row = page._rows("branches_to_label.csv", "node_id")[0]
    assert (row["label"], row["note"]) == ("bad", "misses #1s") and "content" not in row


def test_a_draft_that_abstains_says_so(res):
    empty = {"no_supported_finding": True, "executive_summary": [], "themes": [], "bullets": [],
             "technology_map": [], "not_covered": []}
    _save(res, [_row("n3", 3, empty)])
    ev.write_label_files([], [_row("n3", 3, empty)])
    assert "No supported finding" in str(page._card("branches"))
    assert ev._branch_summary(empty) == "No supported finding"


def test_the_recompute_button_redraws_the_cards_with_the_new_content(res):
    _save(res, [_row("n1", 1)])
    ev.write_label_files([], [_row("n1", 1)])
    db = res["work"] / "C-fm-abcd1234" / "horizonscan.sqlite"
    db.parent.mkdir(parents=True)
    st = Storage(db)
    st.put(Branch(node_id="n1", run_id="r", depth=1, content=OUTLINE, total_score=0.8))
    st.close()
    out = page._recompute(tuple(None for _ in page.KINDS))
    cards = dict(zip(page.KINDS, out[3:]))
    assert "arxiv:54#0" in _cited(cards["branches"]) and "click Recompute" not in str(cards["branches"])


def _with_parent(res, child_depth=2):
    parent = _row("p1", child_depth - 1, OUTLINE) | {"parent_id": None}
    child = _row("c1", child_depth, DRAFT if child_depth == 3 else OUTLINE) | {"parent_id": "p1"}
    _save(res, [parent, child])
    ev.write_label_files([], [child, parent])  # the child card comes first
    return parent, child


def test_a_mapping_card_folds_its_parent_outline_content_without_its_label(res):
    _with_parent(res, 2)
    page._set_label("branches", "p1", "bad", "SECRET PARENT NOTE")
    card = str(page._card("branches", "c1"))
    assert "Parent outline (show)" in card and "open=False" in card and "parent-c1" in card
    assert card.count("Point 5.4") == 2  # the child's points and, folded, the parent's
    assert "SECRET PARENT NOTE" not in card and "Your label" not in card


def test_a_draft_card_folds_its_parent_mapping_and_an_outline_has_none(res):
    _with_parent(res, 3)
    assert "Parent evidence mapping (show)" in str(page._card("branches", "c1"))
    _with_parent(res, 2)
    assert "Parent " not in str(page._card("branches", "p1"))  # p1 is an outline here


def test_recompute_fills_in_a_missing_parent_id(res):
    rows = [_row("c1", 2, OUTLINE)]  # content from #55, but saved before parents were kept
    _save(res, rows)
    ev.write_label_files([], rows)
    assert "Parent outline not in these results yet: click Recompute." in str(page._card("branches"))
    db = res["work"] / "C-fm-abcd1234" / "horizonscan.sqlite"
    db.parent.mkdir(parents=True)
    st = Storage(db)
    st.put(Branch(node_id="c1", parent_id="p0", run_id="r", depth=2, content=OUTLINE, total_score=0.8))
    st.close()
    ev.recompute_summary()
    saved = json.loads((res["results"] / "results.json").read_text())["runs"][0]["branch_rows"][0]
    assert saved["parent_id"] == "p0"
    assert "The parent is not among the scored branches." in str(page._card("branches"))


def test_clicking_recompute_runs_the_registered_callback(res, monkeypatch):
    """The callback itself, not just the helper: its click-count argument once shadowed `_recompute`."""
    _save(res, [_row("n1", 1, OUTLINE)])
    ev.write_label_files([], [_row("n1", 1, OUTLINE)])
    callbacks = {}

    class App:
        def callback(self, *a, **k):
            def deco(fn):
                callbacks[fn.__name__] = fn
                return fn
            return deco

    page.register(App())
    monkeypatch.setattr(page, "ctx", type("Ctx", (), {"triggered_id": "ev-recompute"})())
    out = callbacks["start"](None, None, 3, *(None for _ in page.KINDS))
    assert out[0] == page._recompute_msg()
