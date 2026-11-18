"""Start runs in their own worker process, one run per profile at a time.

The web app stays responsive because each run is a separate process. A file lock per
profile makes a second start wait until the first finishes.
"""
from __future__ import annotations

import fcntl
import os
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator

from .config import ROOT, data_dir, get_config
from .schemas import Run
from .storage import Storage, get_storage


def lock_path(profile_id: str):
    d = data_dir() / "locks"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{profile_id}.lock"


@contextmanager
def profile_lock(profile_id: str) -> Iterator[None]:
    with open(lock_path(profile_id), "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)  # blocks while another run of this profile holds it
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def lock_free(profile_id: str) -> bool:
    """True when no worker process holds this profile's lock."""
    with open(lock_path(profile_id), "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(fh, fcntl.LOCK_UN)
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


def start_run(profile_id: str, mode: str = "full", storage: Storage | None = None) -> Run:
    """Queue a run and start its worker process. Returns the queued run."""
    storage = storage or get_storage()
    run = Run(profile_id=profile_id, mode=mode, status="queued", stage="queued")
    storage.put(run)
    log_dir = data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / f"{run.run_id}.log", "w")
    subprocess.Popen(
        [sys.executable, "-m", "horizonscan.cli", "run", "--profile", profile_id, "--run-id", run.run_id,
         "--mode", mode],
        cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    return run
