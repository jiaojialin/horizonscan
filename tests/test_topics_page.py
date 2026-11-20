"""The Topics page: rows open a topic; the step-by-step flow shows only for an open topic or while adding one."""
from __future__ import annotations

from dash import dcc
from helpers import make_profile


def _find(node, id_):
    if getattr(node, "id", None) == id_:
        return node
    kids = getattr(node, "children", None)
    for k in kids if isinstance(kids, (list, tuple)) else ([kids] if kids is not None else []):
        hit = _find(k, id_)
        if hit is not None:
            return hit
    return None


def test_no_picker_dropdown_and_rows_say_they_open(keys):
    from horizonscan.web.pages import profiles as page

    make_profile()
    view = page.layout("")
    picked = _find(view, "pick-profile")
    assert isinstance(picked, dcc.Store)  # the open topic is kept, not picked from a dropdown
    assert "Click a topic to open it" in str(view)
    table = str(page.profile_table())
    assert "Open ›" in table and "pick-row" in table


def test_flow_shows_only_for_an_open_topic_or_while_adding(keys):
    from horizonscan.web.pages import profiles as page

    p = make_profile()
    hidden = {"display": "none"}
    work, add, title, tools, doc = page.workspace_view(None, False)
    assert work == hidden and add == {} and tools == hidden and doc == {}  # nothing open: Add a topic, explained
    work, add, title, tools, doc = page.workspace_view(None, True)
    assert work == {} and add == hidden and title == "Add a topic" and tools == hidden
    work, add, title, tools, doc = page.workspace_view(p.id, False)
    assert work == {} and add == {} and p.name in str(title) and tools == {} and doc == hidden  # compact
    assert page.workspace_view("deleted-topic", False)[0] == hidden


def test_add_a_topic_explains_the_flow(keys):
    from horizonscan.web.pages import profiles as page

    doc = str(page.add_topic_doc())
    for step in ("Describe the topic", "Make a plan", "Review and approve", "Schedule or run", "Read the summary"):
        assert step in doc
    assert "new-profile" in doc and "Add a topic" in doc
