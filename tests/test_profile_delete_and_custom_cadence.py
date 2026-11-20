"""Deleting a topic, and a custom every-N-days cadence."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from helpers import approve, make_profile

from horizonscan.profiles import delete_profile, load_profile, profile_check, profile_path, set_cadence, to_yaml
from horizonscan.retrieval.search_plan import plan_status
from horizonscan.scheduler import next_due
from horizonscan.schemas import KV, Claim, Digest, Feedback, Profile, Run, SearchPlan
from horizonscan.storage import get_storage

# ---------------------------------------------------------------- custom cadence


def test_custom_cadence_needs_a_number_of_days(keys):
    base = make_profile().model_dump(mode="json", exclude={"fingerprint"})
    bad = profile_check({**base, "cadence": "custom"})
    assert not bad.ok and any(e.startswith("cadence_days:") for e in bad.errors)
    for days in (0, 366, 2.5):
        assert not profile_check({**base, "cadence": "custom", "cadence_days": days}).ok
    ok = profile_check({**base, "cadence": "custom", "cadence_days": 3}).profile
    assert ok.interval_days == 3 and ok.cadence_label == "every 3 days"
    assert profile_check({**base, "cadence": "custom", "cadence_days": 1}).profile.cadence_label == "daily"
    weekly = profile_check({**base, "cadence": "weekly", "cadence_days": 3}).profile
    assert weekly.cadence_days is None and weekly.interval_days == 7  # days only count with custom


def test_cadence_days_is_saved_only_for_custom_and_does_not_change_the_fingerprint(keys):
    p = make_profile()
    assert "cadence_days" not in to_yaml(p)  # old files stay as they were
    custom = Profile.model_validate({**p.model_dump(mode="json", exclude={"fingerprint"}), "cadence": "custom",
                                     "cadence_days": 10})
    assert "cadence_days: 10" in to_yaml(custom) and profile_check(to_yaml(custom)).profile.cadence_days == 10
    assert custom.fingerprint == p.fingerprint  # how often it runs does not change what it fetches


def test_scheduler_uses_the_custom_interval(keys):
    p = make_profile()
    st = get_storage()
    last = datetime.now(timezone.utc) - timedelta(days=1)
    st.put(Run(profile_id=p.id, started_at=last, status="delivered"))
    assert next_due(p, st) == last + timedelta(days=7)
    p = set_cadence(p.id, "custom", 4)
    assert next_due(p, st) == last + timedelta(days=4)


def test_set_cadence_rejects_custom_without_days(keys):
    p = make_profile()
    with pytest.raises(ValueError, match="cadence_days"):
        set_cadence(p.id, "custom", None)
    assert load_profile(p.id).cadence.value == "weekly"


def test_step_3_custom_cadence_keeps_the_plan(keys):
    from horizonscan.web.pages import profiles as page

    p = make_profile()
    approve(p)
    view = str(page.schedule_view(load_profile(p.id), "approved"))
    assert "Custom" in view and "cadence-days" in view
    msg, tick = page.cadence_picked(p.id, "custom", 5, 1)
    assert "every 5 days" in str(msg) and tick == 2
    after = load_profile(p.id)
    assert after.cadence.value == "custom" and after.cadence_days == 5 and plan_status(after) == "approved"
    assert page.cadence_picked(p.id, "custom", 5, 2) == (page.no_update, page.no_update)  # redraw: no-op
    assert "every 9 days" in str(page.cadence_picked(p.id, "custom", "9", 2)[0])  # a new number of days saves
    for bad in (None, 0, 2.5, "x", 400):
        msg, tick = page.cadence_picked(p.id, "custom", bad, 3)
        assert "whole number" in str(msg) and tick is page.no_update
    assert load_profile(p.id).cadence_days == 9
    page.cadence_picked(p.id, "weekly", 9, 3)
    assert load_profile(p.id).cadence_days is None
    assert "Custom" in str(page.form_fields()) and "f-cadence-days" in str(page.form_fields())


# ---------------------------------------------------------------- delete


def _history(p, st):
    run = st.put(Run(profile_id=p.id, status="delivered"))
    digest = st.put(Digest(run_id=run.run_id, profile_id=p.id))
    st.put(Claim(digest_id=digest.digest_id, text="a claim"))
    st.put(Feedback(run_id=run.run_id, profile_id=p.id, target_id="x", rating="relevant"))
    st.kv_set(f"checkpoint:{run.run_id}", {"sources": {}})
    st.kv_set(f"dryrun:{p.id}", {"sources": {}})
    return run, digest


def test_delete_removes_the_profile_and_only_its_history(keys):
    st = get_storage()
    keep = make_profile(id="other-topic", name="Other")
    approve(keep)
    _history(keep, st)
    p = make_profile()
    approve(p)
    run, digest = _history(p, st)

    assert delete_profile(p.id) == {"runs": 1, "summaries": 1}
    assert not profile_path(p.id).exists()
    for cls in (Run, Digest, Feedback, SearchPlan):
        assert st.find(cls, profile_id=p.id) == []
    assert st.find(Claim, digest_id=digest.digest_id) == []
    assert st.get(KV, f"checkpoint:{run.run_id}") is None and st.get(KV, f"dryrun:{p.id}") is None
    # The other topic is untouched.
    assert profile_path(keep.id).exists() and plan_status(load_profile(keep.id)) == "approved"
    assert len(st.find(Run, profile_id=keep.id)) == 1 and len(st.find(Digest, profile_id=keep.id)) == 1
    assert st.get(KV, f"dryrun:{keep.id}") is not None
    # Made again with the same id, it starts clean: no old plan, runs or summaries.
    p2 = make_profile()
    assert plan_status(p2) == "no plan" and next_due(p2, st) is None


def test_delete_waits_for_a_running_run(keys):
    st = get_storage()
    p = make_profile()
    st.put(Run(profile_id=p.id, status="running"))
    with pytest.raises(ValueError, match="run of this topic is going"):
        delete_profile(p.id)
    assert profile_path(p.id).exists()
    with pytest.raises(FileNotFoundError):
        delete_profile("no-such-topic")


def test_delete_in_the_page_asks_first_then_clears_the_pick(keys):
    from horizonscan.web.pages import profiles as page

    st = get_storage()
    p = make_profile()
    approve(p)
    _history(p, st)
    question = str(page.delete_question(load_profile(p.id)))
    assert "1 run " in question and "1 summary " in question and "cannot be undone" in question
    assert "wait for it to finish" not in question
    empty = make_profile(id="empty-topic", name="Empty")
    assert "0 runs" in str(page.delete_question(empty)) and "0 summaries" in str(page.delete_question(empty))
    st.put(Run(profile_id=empty.id, status="running"))
    assert "wait for it to finish" in str(page.delete_question(empty))
    assert page.delete_confirmed(None, p.id, 0) == (page.no_update,) * 5  # the button drawn, not pressed
    for typed in (None, "", "delete", "I confirm"):  # without the phrase nothing is deleted
        style, msg, table, picked, tick = page.delete_confirmed(1, p.id, 0, typed)
        assert "Not deleted" in str(msg) and picked is page.no_update and page.profile_path(p.id).exists()
    assert page.delete_phrase_ok("  i confirm  to DELETE ") and not page.delete_phrase_ok("I confirm to delete it")
    assert "I confirm to delete" in question
    style, msg, table, picked, tick = page.delete_confirmed(1, p.id, 0, "I confirm to delete")
    assert style == {"display": "none"} and "with 1 run and 1 summary" in str(msg) and picked is None and tick == 1
    assert p.id not in str(table)
    style, msg, *rest = page.delete_confirmed(1, p.id, 1, "I confirm to delete")  # pressed again: gone
    assert "already deleted" in str(msg) and rest[1] is None and p.id not in str(rest[0])
