"""APScheduler jobs inside the web app.

Every hour (while the web app runs) the scheduler starts each profile whose cadence
says it is due. When the app starts again after being closed, it runs any profile
that came due in the meantime.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler

from .config import get_config, missing_required_keys
from .profiles import list_profiles
from .retrieval.search_plan import approved_plan
from .runner import active_run, start_run
from .schemas import Profile, Run
from .storage import Storage, get_storage

log = logging.getLogger("horizonscan.scheduler")


def retry_delay(failures: int, interval: timedelta) -> timedelta:
    """How long after the latest of `failures` failed runs in a row to try again: failed_retry_hours, doubling with
    each failure, never longer than the cadence."""
    first = timedelta(hours=float(get_config().run.get("failed_retry_hours", 1)))
    delay = first
    for _ in range(max(failures - 1, 0)):  # doubling step by step stops at the cadence, so it cannot overflow
        if delay >= interval:
            break
        delay *= 2
    return min(delay, interval)


def next_due(profile: Profile, storage: Storage) -> datetime | None:
    """When the profile is next due. None means it has never run, so it is due now.

    After a run that succeeded, one cadence after it started. After a failed run, sooner (retry_delay), so a
    failure caused by a network blip or a quota that has since reset does not cost a whole cadence. The window
    of the retry still starts where the last successful run's window ended, so nothing is skipped.
    """
    runs = sorted((r for r in storage.find(Run, profile_id=profile.id) if r.mode == "full" and r.status != "queued"),
                  key=lambda r: r.started_at)
    if not runs:
        return None
    interval = timedelta(days=profile.interval_days)
    last = runs[-1]
    if last.status != "failed":
        return last.started_at + interval
    failures = 0
    for r in reversed(runs):
        if r.status != "failed":
            break
        failures += 1
    return (last.ended_at or last.started_at) + retry_delay(failures, interval)


def due_profiles(storage: Storage | None = None, now: datetime | None = None) -> list[Profile]:
    storage = storage or get_storage()
    now = now or datetime.now(timezone.utc)
    profiles, _ = list_profiles()
    out = []
    for p in profiles:
        if not p.schedule_on or approved_plan(p, storage) is None or active_run(p.id, storage):
            continue
        due = next_due(p, storage)
        if due is None or due <= now:
            out.append(p)
    return out


def check_and_start(storage: Storage | None = None) -> list[str]:
    if missing_required_keys():
        log.info("scheduler: required keys missing; no runs started")
        return []
    started = []
    for p in due_profiles(storage):
        run = start_run(p.id, storage=storage)
        started.append(run.run_id)
        log.info("scheduler started %s for %s", run.run_id, p.id)
    return started


_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> BackgroundScheduler:
    global _scheduler
    if _scheduler is None:
        minutes = int(get_config().run["schedule_check_minutes"])
        _scheduler = BackgroundScheduler(timezone="UTC")
        _scheduler.add_job(check_and_start, "interval", minutes=minutes, id="due-check",
                           next_run_time=datetime.now(timezone.utc) + timedelta(seconds=20))
        _scheduler.start()
    return _scheduler
