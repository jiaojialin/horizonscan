"""Start runs in their own worker process, one run per profile at a time.

The web app stays responsive because each run is a separate process. A file lock per
profile makes a second start wait until the first finishes.
"""
from __future__ import annotations

import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator

from filelock import FileLock, Timeout

from .config import ROOT, data_dir, get_config
from .schemas import Run
from .storage import Storage, get_storage


def lock_path(profile_id: str):
    d = data_dir() / "locks"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{profile_id}.lock"


@contextmanager
def profile_lock(profile_id: str) -> Iterator[None]:
    """Blocks while another run of this profile holds the lock (works on macOS, Linux and Windows)."""
    with FileLock(str(lock_path(profile_id))):
        yield


def lock_free(profile_id: str) -> bool:
    """True when no worker process holds this profile's lock."""
    lock = FileLock(str(lock_path(profile_id)))
    try:
        lock.acquire(timeout=0)
    except Timeout:
        return False
    lock.release()
    return True


def active_run(profile_id: str, storage: Storage | None = None) -> Run | None:
    """The queued or running run for a profile. A run whose worker died is marked failed (interrupted)."""
    storage = storage or get_storage()
    runs = [r for r in storage.find(Run, profile_id=profile_id) if r.status in ("queued", "running")]
    if not runs:
        return None
    grace = timedelta(seconds=int(get_config().run["stale_run_grace_seconds"]))
    now = datetime.now(timezone.utc)
    if lock_free(profile_id):
        for r in runs:
            if now - r.started_at > grace:
                r.status, r.error, r.ended_at = "failed", "interrupted: the worker process stopped", now
                storage.put(r)
        runs = [r for r in runs if r.status in ("queued", "running")]
    return max(runs, key=lambda r: r.started_at) if runs else None


def start_run(profile_id: str, mode: str = "full", storage: Storage | None = None,
              resume_from: str | None = None) -> Run:
    """Queue a run and start its worker process. Returns the queued run.

    resume_from: a failed run of this profile; the new run reuses the sources that run already searched.
    """
    storage = storage or get_storage()
    run = Run(profile_id=profile_id, mode=mode, status="queued", stage="queued", resumed_from=resume_from)
    storage.put(run)
    extra = ["--resume-from", resume_from] if resume_from else []
    log_dir = data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / f"{run.run_id}.log", "w")
    subprocess.Popen(
        [sys.executable, "-m", "horizonscan.cli", "run", "--profile", profile_id, "--run-id", run.run_id,
         "--mode", mode, *extra],
        cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    log.close()  # the child keeps its own handle
    return run


class CannotResume(ValueError):
    """The run cannot be resumed; the message says why, in plain words."""


def resume_run(run_id: str, storage: Storage | None = None) -> Run:
    """Start a new run that resumes a failed one: the sources it already searched are not searched again."""
    from .checkpoint import can_resume, resumed_by
    from .config import missing_required_keys

    storage = storage or get_storage()
    old = storage.get(Run, run_id)
    if old is None:
        raise CannotResume(f"There is no run {run_id}.")
    if old.status != "failed":
        raise CannotResume(f"Run {run_id} {old.status.replace('_', ' ')}; only a failed run can be resumed.")
    if not can_resume(old, storage):
        raise CannotResume(f"Run {run_id} was already resumed by run {resumed_by(run_id, storage).run_id}.")
    if active_run(old.profile_id, storage):
        raise CannotResume(f"A run of {old.profile_id} is going now. Resume after it finishes.")
    if missing_required_keys():
        raise CannotResume(f"Set these keys on the Setup page first: {', '.join(missing_required_keys())}.")
    return start_run(old.profile_id, old.mode, storage, resume_from=old.run_id)
