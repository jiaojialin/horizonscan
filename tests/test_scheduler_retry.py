"""A scheduled topic profile whose last run failed tries again within hours, not a whole cadence later."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from helpers import approve, make_profile

from horizonscan.profiles import set_cadence
from horizonscan.scheduler import due_profiles, next_due, retry_delay
from horizonscan.schemas import Run
from horizonscan.storage import get_storage

T0 = datetime(2026, 10, 1, 9, 0, tzinfo=timezone.utc)


def _run(p, st, status, at, minutes=10):
    return st.put(Run(profile_id=p.id, status=status, started_at=at, ended_at=at + timedelta(minutes=minutes)))


def test_retry_delay_doubles_and_stops_at_the_cadence(keys):
    week = timedelta(days=7)
    assert [retry_delay(n, week) for n in (1, 2, 3, 4)] == [timedelta(hours=h) for h in (1, 2, 4, 8)]
    assert retry_delay(20, week) == week
    assert retry_delay(10_000, week) == week  # many failures in a row: no timedelta overflow
    assert retry_delay(3, timedelta(days=1)) == timedelta(hours=4) and retry_delay(9, timedelta(days=1)) == timedelta(days=1)


def test_a_failed_run_is_retried_soon_with_backoff(keys):
    st = get_storage()
    p = make_profile()  # weekly
    _run(p, st, "delivered", T0)
    assert next_due(p, st) == T0 + timedelta(days=7)
    f1 = _run(p, st, "failed", T0 + timedelta(days=7), minutes=30)
    assert next_due(p, st) == f1.ended_at + timedelta(hours=1)  # counted from when it failed
    f2 = _run(p, st, "failed", f1.ended_at + timedelta(hours=1))
    assert next_due(p, st) == f2.ended_at + timedelta(hours=2)
    ok = _run(p, st, "no_new_findings", f2.ended_at + timedelta(hours=2))
    assert next_due(p, st) == ok.started_at + timedelta(days=7)  # a success resets it


def test_a_failed_first_run_is_retried_too(keys):
    st = get_storage()
    p = make_profile()
    approve(p)
    f = _run(p, st, "failed", datetime.now(timezone.utc) - timedelta(hours=2))
    assert next_due(p, st) == f.ended_at + timedelta(hours=1)
    assert [x.id for x in due_profiles(st)] == [p.id]


def test_retry_never_waits_longer_than_a_custom_cadence(keys):
    st = get_storage()
    p = set_cadence(make_profile().id, "custom", 2)
    for k in range(8):
        last = _run(p, st, "failed", T0 + timedelta(hours=k), minutes=1)
    assert next_due(p, st) == last.ended_at + timedelta(days=2)


def test_step_3_says_the_next_run_is_a_retry(keys):
    from horizonscan.profiles import load_profile
    from horizonscan.web.pages import profiles as page

    st = get_storage()
    p = make_profile()
    approve(p)
    _run(p, st, "delivered", T0)
    assert "a retry" not in str(page.schedule_view(load_profile(p.id), "approved"))
    _run(p, st, "failed", T0 + timedelta(days=7))
    assert "a retry, because the last run failed" in str(page.schedule_view(load_profile(p.id), "approved"))
