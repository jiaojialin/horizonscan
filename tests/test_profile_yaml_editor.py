"""Step 1 for a picked profile: its YAML in an editable box, a clear check, and saving edits in place."""
from horizonscan.profiles import load_profile, profile_check, profile_path, save_profile, to_yaml

BASE = "id: ed1\nname: Editor test\nscope: agents\nwindow_days: 30\nsources: [arxiv]\n"


def test_check_names_unknown_keys_and_suggests_the_right_one():
    errs = profile_check(BASE + "sorces: [github]\n").errors
    assert len(errs) == 1 and errs[0].startswith("sorces: unknown key (did you mean 'sources'?)")
    assert "Allowed keys:" in errs[0] and "Extra inputs" not in errs[0]


def test_check_points_at_yaml_syntax_errors():
    err = profile_check("id: ed1\nname: Note: x\n").errors[0]
    assert err.startswith("not valid YAML at line 2, column") and "quotes" in err
    err = profile_check(BASE + "include:\n\t- a\n").errors[0]
    assert "line 7" in err and "tabs" in err
    assert "mapping of keys" in profile_check("- a\n- b\n").errors[0]


def test_editor_mode_for_new_and_picked_profiles():
    from horizonscan.web.pages.profiles import editor_mode

    tools, title, _, overwrite, label = editor_mode(None, False)
    assert tools == {} and title == "Draft (YAML)" and overwrite == {} and label == "Save topic profile"
    tools, title, hint, overwrite, label = editor_mode("ed1", False)
    assert tools == {"display": "none"} and title == "Topic profile (YAML)" and "Draft" not in title
    assert overwrite == {"display": "none"} and label == "Save changes" and "Edit the YAML" in hint
    tools, *_ = editor_mode("ed1", True)
    assert tools == {}  # Change with the assistant opens the chat


def test_save_edits_to_a_picked_profile_in_place(isolated):
    from horizonscan.web.pages.profiles import save_outcome

    save_profile(profile_check(BASE).profile)
    edited = to_yaml(load_profile("ed1")).replace("name: Editor test", "name: Edited")
    msg, res = save_outcome(edited, [], "ed1")  # no overwrite tick needed for the picked profile
    assert res and load_profile("ed1").name == "Edited" and "Saved ed1.yaml" in str(msg.children)

    msg, res = save_outcome(edited.replace("scope: agents", "scope: ''"), [], "ed1")
    assert res is None and load_profile("ed1").name == "Edited"

    # Changing the id saves a new profile and leaves the picked one alone; an id that is taken is refused.
    msg, res = save_outcome(edited.replace("id: ed1", "id: ed2"), [], "ed1")
    assert res and profile_path("ed2").exists() and profile_path("ed1").exists()
    assert "ed1 is unchanged" in str(msg.children)
    msg, res = save_outcome(edited.replace("id: ed1", "id: ed2"), ["yes"], "ed1")
    assert res is None and "already exists" in str(msg.children)


def test_check_view_flags_unsaved_edits():
    from horizonscan.web.pages.profiles import _check_view

    def text(node):
        if isinstance(node, str):
            return node
        kids = getattr(node, "children", None)
        kids = kids if isinstance(kids, list) else [kids]
        return "".join(text(k) for k in kids if k is not None)

    assert "Unsaved changes" not in text(_check_view(BASE, BASE))
    assert "Unsaved changes" in text(_check_view(BASE + "notify: a@b.c\n", BASE))
    assert "Unsaved changes" not in text(_check_view(BASE, ""))  # a new profile's draft has nothing saved to compare


def test_summaries_are_marked_by_outcome(isolated):
    from datetime import datetime, timedelta

    from horizonscan.schemas import Digest
    from horizonscan.storage import get_storage
    from horizonscan.web.pages.profiles import digest_view

    p = profile_check(BASE).profile
    save_profile(p)
    st = get_storage()
    t = datetime(2026, 11, 19, 9)
    st.put(Digest(digest_id="d-ok", run_id="r1", profile_id=p.id, status="delivered", summary="Two new agents.",
                  created_at=t))
    st.put(Digest(digest_id="d-bad", run_id="r2", profile_id=p.id, status="failed", summary="Harvest failed.",
                  created_at=t + timedelta(hours=1)))
    rows = digest_view(p).children
    assert [r.className for r in rows] == ["digest-row bad", "digest-row ok"]  # newest first
    badges = [r.children[0] for r in rows]
    assert [b.className for b in badges] == ["digest-badge bad", "digest-badge ok"]
    assert [b.children[1] for b in badges] == ["Failed", "Delivered"]
