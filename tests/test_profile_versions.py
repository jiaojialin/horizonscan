"""Versions of a topic profile's search: the first run of a version looks back first_run_window_days, later runs
of that version pick up where the last one ended."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from helpers import approve, clients, make_profile

from horizonscan import versions
from horizonscan.profiles import delete_profile, load_profile, profile_check, profile_path, to_yaml
from horizonscan.retrieval.search_plan import approved_plan, decide, edit_plan, make_plan
from horizonscan.schemas import KV, Profile, Run
from horizonscan.storage import get_storage

NOW = datetime(2026, 10, 8, 12, 0, tzinfo=timezone.utc)


def _done(p, version, start, end, status="delivered"):
    return get_storage().put(Run(profile_id=p.id, status=status, started_at=end, window_start=start, window_end=end,
                                 profile_version=version))


def _edit(plan, term):
    return edit_plan(plan.plan_id, {q.source: {"terms": [term, *q.terms], "qualifiers": q.qualifiers}
                                    for q in plan.queries})[0]


# ---------------------------------------------------------------- the rename


def test_old_files_with_window_days_still_load_and_keep_their_fingerprint(keys):
    new = make_profile(first_run_window_days=14)
    old_text = to_yaml(new).replace("first_run_window_days:", "window_days:")
    res = profile_check(old_text)
    assert res.ok, res.errors
    assert res.profile.first_run_window_days == 14 and res.profile.fingerprint == new.fingerprint
    assert "first_run_window_days: 14" in to_yaml(res.profile) and "\nwindow_days" not in to_yaml(res.profile)
    assert not profile_check(old_text.replace("window_days: 14", "window_days:")).ok


# ---------------------------------------------------------------- numbering


def test_each_new_search_is_a_new_version_and_the_same_one_keeps_its_number(keys):
    p = make_profile()
    v1 = approve(p)
    assert v1.version == 1
    v2 = decide(_edit(v1, "agent memory").plan_id, True)
    assert v2.version == 2
    assert decide(v2.plan_id, True).version == 2  # approved again unchanged
    same = make_plan(p, use_llm=False)  # a new plan with the original terms
    assert decide(same.plan_id, True).version == 1


def test_a_changed_topic_profile_is_a_new_version(keys):
    p = make_profile()
    approve(p)
    changed = make_profile(include=["multi-agent", "tool use"])
    assert approve(changed).version == 2


# ---------------------------------------------------------------- windows


def test_first_run_of_a_version_looks_back_then_runs_continue(keys):
    st = get_storage()
    p = make_profile(first_run_window_days=30)
    plan = approve(p)
    start, end, first, v = versions.window(p, plan, st, NOW)
    assert (start, end, first, v) == (NOW - timedelta(days=30), NOW, True, 1)
    _done(p, 1, NOW - timedelta(days=30), NOW)
    later = NOW + timedelta(days=1)
    assert versions.window(p, plan, st, later)[:3] == (NOW, later, False)  # a manual run a day later: one day

    # The plan is edited and approved: version 2's first run looks back 30 days again.
    v2 = decide(_edit(plan, "agent memory").plan_id, True)
    assert versions.window(p, v2, st, later)[:4] == (later - timedelta(days=30), later, True, 2)
    _done(p, 2, later - timedelta(days=30), later)
    assert versions.window(p, v2, st, later + timedelta(days=7))[0] == later
    # Failed runs never count.
    _done(p, 2, later, later + timedelta(days=7), status="failed")
    assert versions.window(p, v2, st, later + timedelta(days=8))[0] == later


def test_a_plan_with_unsaved_edits_gets_the_first_run_window_in_a_dry_run(keys):
    from horizonscan import dry_run as dr

    p = make_profile()
    plan = approve(p)
    _done(p, 1, NOW - timedelta(days=30), NOW)
    trial = plan.model_copy(deep=True)
    trial.queries[0].terms = ["something new"]
    assert dr.run_window(p, now=NOW + timedelta(days=1))[2] is False  # the approved plan continues
    assert dr.run_window(p, now=NOW + timedelta(days=1), plan=trial)[2] is True


def test_runs_from_before_versions_belong_to_the_approved_plan(keys):
    st = get_storage()
    p = make_profile()
    plan = approve(p)
    st.kv_set(versions.kv_key(p.id), None)  # as before this change: no versions, runs without one
    st.delete(KV, versions.kv_key(p.id))
    plan.version = None
    st.put(plan)
    _done(p, None, NOW - timedelta(days=30), NOW)
    assert versions.window(p, plan, st, NOW + timedelta(days=1))[:4] == (NOW, NOW + timedelta(days=1), False, 1)
    # Then the plan is edited in place and approved: that is version 2, and it looks back again.
    v2 = decide(_edit(plan, "agent memory").plan_id, True)
    assert v2.version == 2 and versions.window(p, v2, st, NOW + timedelta(days=1))[2] is True


# ---------------------------------------------------------------- runs record their version


@pytest.fixture
def piped(fake_llm, cfg, keys, monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)
    cfg["retrieval"]["relevance_gate"] = 0.05
    from horizonscan.ingestion.worker import Worker
    from horizonscan.pipeline import Pipeline
    from horizonscan.synthesis.mcp_server import LocalBranches

    return lambda: Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                            notify=False)


def test_a_run_records_its_plan_and_version_and_the_next_version_looks_back(piped):
    p = make_profile()
    plan = approve(p)
    run = piped().run(p)
    assert (run.plan_id, run.profile_version) == (plan.plan_id, 1)
    assert run.window_end - run.window_start == timedelta(days=30)
    second = piped().run(p)
    assert second.window_start == run.window_end and second.profile_version == 1
    v2 = decide(_edit(approved_plan(load_profile(p.id)), "agent memory").plan_id, True)
    third = piped().run(p)
    assert third.profile_version == v2.version == 2
    assert third.window_end - third.window_start == timedelta(days=30)


# ---------------------------------------------------------------- page and delete


def test_step_3_says_which_days_the_next_run_searches(keys):
    from horizonscan.web.pages import profiles as page

    p = make_profile()
    plan = approve(p)
    note = str(page.window_note(p))
    assert "last 30 days" in note and "first run of plan version 1" in note
    _done(p, 1, NOW - timedelta(days=30), NOW)
    assert "where the last run of plan version 1 ended" in str(page.window_note(p))
    assert "version 1" in str(page.plan_editor(p, plan, "approved"))


def test_delete_forgets_the_versions(keys):
    st = get_storage()
    p = make_profile()
    approve(p)
    assert st.kv_get(versions.kv_key(p.id))
    delete_profile(p.id)
    assert st.get(KV, versions.kv_key(p.id)) is None and not profile_path(p.id).exists()
    assert approve(make_profile()).version == 1
