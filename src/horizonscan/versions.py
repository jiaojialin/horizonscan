"""Versions of a topic profile, and the time window each run searches.

A version is one approved search: the topic profile's fingerprint (every field that changes what a run fetches) plus
the approved plan's terms, qualifiers and feeds. Approving a plan whose content differs from every earlier version
makes a new version; approving the same content again keeps its number. Each run records the version it used.

The first run of a version looks back first_run_window_days; later runs of that version pick up where the previous
successful one ended. So after the topic profile or its plan changes, the new search covers the full window once
(items an earlier version already used are still skipped as duplicates), and runs never search the same days twice
with the same search. Runs from before versions existed count as version 1.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from .config import get_config
from .schemas import Profile, Run, SearchPlan
from .storage import Storage, get_storage

DONE_STATUSES = ("delivered", "held_for_review", "fallback", "no_new_findings")


def kv_key(profile_id: str) -> str:
    return f"plan_versions:{profile_id}"


def content_key(plan: SearchPlan) -> str:
    """What a run would search with this plan. Two plans with the same key are the same version."""
    payload = {"fingerprint": plan.fingerprint,
               "queries": sorted((q.model_dump(mode="json") for q in plan.queries), key=lambda q: q["source"]),
               "feeds": sorted(plan.feeds)}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def _newest_approved(profile_id: str, storage: Storage, exclude: str | None = None) -> SearchPlan | None:
    plans = [p for p in storage.find(SearchPlan, profile_id=profile_id, status="approved") if p.plan_id != exclude]
    return max(plans, key=lambda p: p.approved_at or p.created_at) if plans else None


def entries(profile_id: str, storage: Storage | None = None, exclude: str | None = None) -> list[dict]:
    """The profile's versions, oldest first: [{"version", "key", "at"}].

    The first time a profile that already has runs is asked about, its newest approved plan (other than `exclude`,
    a plan about to be approved) becomes version 1, and those earlier runs belong to it.
    """
    storage = storage or get_storage()
    found = storage.kv_get(kv_key(profile_id))
    if found is not None:
        return list(found)
    out: list[dict] = []
    if any(r.profile_version is None for r in storage.find(Run, profile_id=profile_id)):
        base = _newest_approved(profile_id, storage, exclude)
        out = [{"version": 1, "key": content_key(base) if base else "", "at": _stamp()}]
        storage.kv_set(kv_key(profile_id), out)
    return out


def known_version(plan: SearchPlan, storage: Storage | None = None) -> int | None:
    """The version this plan's content already has, or None if it would be a new one."""
    key = content_key(plan)
    for e in reversed(entries(plan.profile_id, storage)):
        if e["key"] == key:
            return int(e["version"])
    return None


def register(plan: SearchPlan, storage: Storage | None = None) -> int:
    """The plan's version, made a new one if its content is new. Called when a plan is approved and when a run
    starts (for a plan approved before versions existed)."""
    storage = storage or get_storage()
    found = known_version(plan, storage)
    if found is not None:
        return found
    current = entries(plan.profile_id, storage)
    version = max((int(e["version"]) for e in current), default=0) + 1
    storage.kv_set(kv_key(plan.profile_id), current + [{"version": version, "key": content_key(plan), "at": _stamp()}])
    return version


def run_version(run: Run) -> int:
    return run.profile_version if run.profile_version is not None else 1


def last_run_of(profile_id: str, version: int | None, storage: Storage | None = None) -> Run | None:
    """The newest successful full run of this version, or None."""
    if version is None:
        return None
    storage = storage or get_storage()
    done = [r for r in storage.find(Run, profile_id=profile_id)
            if r.status in DONE_STATUSES and r.mode == "full" and run_version(r) == version]
    return max(done, key=lambda r: r.window_end or r.started_at) if done else None


def window(profile: Profile, plan: SearchPlan | None, storage: Storage | None = None,
           now: datetime | None = None) -> tuple[datetime, datetime, bool, int | None]:
    """(start, end, first run of its version?, version) for a run of `plan` now.

    A plan whose content is not a version yet (a draft being dry-run) gets the first-run window.
    """
    storage = storage or get_storage()
    now = now or _now()
    version = known_version(plan, storage) if plan is not None else None
    last = last_run_of(profile.id, version, storage)
    if last is not None:
        # A resumed run keeps the failed run's window, so the next window starts where the latest window ended.
        return last.window_end or last.started_at, now, False, version
    days = profile.first_run_window_days or int(get_config().run["first_run_window_days"])
    return now - timedelta(days=days), now, True, version


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp() -> str:
    return _now().isoformat(timespec="seconds")
