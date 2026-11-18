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

CADENCE = {"daily": timedelta(days=1), "weekly": timedelta(days=7)}


def next_due(profile: Profile, storage: Storage) -> datetime | None:
    """When the profile is next due. None means it has never run, so it is due now."""
    runs = [r for r in storage.find(Run, profile_id=profile.id) if r.mode == "full" and r.status != "queued"]
    if not runs:
        return None
    last = max(r.started_at for r in runs)
    return last + CADENCE[profile.cadence.value]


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
