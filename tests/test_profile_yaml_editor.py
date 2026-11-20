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
    assert tools == {} and title == "Draft (YAML)" and overwrite == {} and label == "Save topic"
    tools, title, hint, overwrite, label = editor_mode("ed1", False)
    assert tools == {"display": "none"} and title == "Topic (YAML)" and "Draft" not in title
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

    # Editing never makes a new profile: a changed id is refused, pointing to Clone.
    msg, res = save_outcome(edited.replace("id: ed1", "id: ed2"), ["yes"], "ed1")
    assert res is None and not profile_path("ed2").exists() and "Clone" in str(msg.children)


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


def test_summaries_are_marked_by_outcome_and_failed_runs_are_not_summaries(isolated):
    from datetime import datetime, timedelta

    from horizonscan.schemas import Digest, Run
    from horizonscan.storage import get_storage
    from horizonscan.web.pages.profiles import digest_view

    p = profile_check(BASE).profile
    save_profile(p)
    st = get_storage()
    t = datetime(2026, 11, 19, 9)
    st.put(Digest(digest_id="d-ok", run_id="r1", profile_id=p.id, status="delivered", summary="Two new agents.",
                  created_at=t))
    st.put(Digest(digest_id="d-rej", run_id="r2", profile_id=p.id, status="rejected", summary="Off topic.",
                  created_at=t + timedelta(hours=1)))
    # A failed run writes a record for its failure notice, but it made no summary.
    st.put(Run(run_id="r3", profile_id=p.id, status="failed"))
    st.put(Digest(digest_id="d-fail", run_id="r3", profile_id=p.id, status="failed", summary="Harvest failed.",
                  created_at=t + timedelta(hours=2)))
    view = digest_view(p)
    rows = view.children[0].children
    assert [r.className for r in rows] == ["digest-row bad", "digest-row ok"]  # newest first; no failed run
    badges = [r.children[0] for r in rows]
    assert [b.children[1] for b in badges] == ["Rejected", "Delivered"]
    assert "1 run failed and made no summary" in str(view.children[1])


def test_clone_copies_the_profile_and_its_plan_but_not_runs(isolated):
    from horizonscan.profiles import clone_profile
    from horizonscan.retrieval.search_plan import decide, latest_plan, make_plan, plan_status
    from horizonscan.schemas import Digest, Run
    from horizonscan.storage import get_storage

    src = profile_check(BASE + "include: [agent memory]\nschedule_on: true\n").profile
    save_profile(src)
    plan = make_plan(src, use_llm=False)
    decide(plan.plan_id, approve=True)
    st = get_storage()
    st.put(Run(profile_id=src.id, window_start=src_window()[0], window_end=src_window()[1]))
    st.put(Digest(run_id="r1", profile_id=src.id, summary="old"))

    copy, cplan = clone_profile(src.id)
    assert copy.id == "ed1-copy" and copy.name == "Editor test (copy)" and copy.schedule_on is False
    assert copy.include == src.include and copy.sources == src.sources
    assert cplan and cplan.profile_id == copy.id and cplan.fingerprint == copy.fingerprint
    assert [q.model_dump() for q in cplan.queries] == [q.model_dump() for q in plan.queries]
    assert plan_status(load_profile(copy.id)) == "needs approval"  # approving is a decision about the new profile
    assert plan_status(load_profile(src.id)) == "approved" and latest_plan(src.id).plan_id == plan.plan_id
    assert st.find(Run, profile_id=copy.id) == [] and st.find(Digest, profile_id=copy.id) == []
    assert clone_profile(src.id)[0].id == "ed1-copy-2"  # a second copy gets the next free id


def test_clone_without_a_current_plan(isolated):
    from horizonscan.profiles import clone_profile

    save_profile(profile_check(BASE).profile)
    copy, plan = clone_profile("ed1")
    assert plan is None and profile_path(copy.id).exists()


def src_window():
    from datetime import datetime, timedelta, timezone

    end = datetime(2026, 11, 19, tzinfo=timezone.utc)
    return end - timedelta(days=30), end


def test_saving_a_new_profile_keeps_its_message_when_it_is_picked(isolated):
    from dash import no_update

    from horizonscan.web.pages.profiles import picked_editor

    save_profile(profile_check(BASE).profile)
    text, saved, overwrite, assist, msg, just = picked_editor("ed1", "ed1")  # Save picked what it just saved
    assert text == saved and "id: ed1" in text and msg is no_update and just is None
    assert picked_editor("ed1", None)[4] == ""  # any other pick clears the old message
    assert picked_editor(None, None)[:2] == ("", "")
