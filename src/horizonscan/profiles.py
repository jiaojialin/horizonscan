"""Load, validate and fingerprint topic profiles (one YAML file per topic)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from .config import profiles_dir
from .schemas import Profile

EXAMPLE_ID = "example"


@dataclass
class CheckResult:
    ok: bool
    profile: Profile | None
    errors: list[str]


def profile_check(text_or_data: str | dict) -> CheckResult:
    """Parse YAML and validate it against the Profile schema. Rejects no scope / no window."""
    try:
        data = yaml.safe_load(text_or_data) if isinstance(text_or_data, str) else dict(text_or_data)
    except yaml.YAMLError as exc:
        return CheckResult(False, None, [f"not valid YAML: {exc}"])
    if not isinstance(data, dict):
        return CheckResult(False, None, ["a topic profile must be a YAML mapping"])
    errors = []
    if not data.get("scope"):
        errors.append("scope: a topic profile must name a scope")
    if data.get("window_days") in (None, ""):
        errors.append("window_days: a topic profile must set a time window")
    data.pop("fingerprint", None)
    try:
        profile = Profile.model_validate(data)
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(p) for p in err["loc"]) or "profile"
            msg = f"{loc}: {err['msg'].removeprefix('Value error, ')}"
            if msg not in errors:
                errors.append(msg)
        return CheckResult(False, None, errors)
    if errors:
        return CheckResult(False, None, errors)
    return CheckResult(True, profile, [])


def to_yaml(profile: Profile) -> str:
    data = profile.model_dump(mode="json", exclude={"fingerprint"})
    if data.get("cadence_days") is None:
        data.pop("cadence_days", None)  # only custom cadences have it
    order = ["id", "name", "scope", "include", "exclude", "sources", "feeds", "window_days",
             "cadence", "cadence_days", "notify", "schedule_on"]
    ordered = {k: data[k] for k in order if k in data}
    return yaml.safe_dump(ordered, sort_keys=False, allow_unicode=True, width=88)


def profile_path(profile_id: str, directory: Path | None = None) -> Path:
    return (directory or profiles_dir()) / f"{profile_id}.yaml"


def load_profile(profile_id: str, directory: Path | None = None) -> Profile:
    path = profile_path(profile_id, directory)
    result = profile_check(path.read_text(encoding="utf-8"))
    if not result.ok:
        raise ValueError(f"{path.name}: " + "; ".join(result.errors))
    return result.profile


def list_profiles(directory: Path | None = None) -> tuple[list[Profile], dict[str, list[str]]]:
    """All valid profiles, plus errors for files that fail profile check."""
    directory = directory or profiles_dir()
    good, bad = [], {}
    for path in sorted(directory.glob("*.yaml")):
        if path.stem == EXAMPLE_ID:
            continue
        result = profile_check(path.read_text(encoding="utf-8"))
        if result.ok:
            if result.profile.id != path.stem:
                bad[path.name] = [f"id '{result.profile.id}' does not match the file name"]
            else:
                good.append(result.profile)
        else:
            bad[path.name] = result.errors
    return good, bad


def save_profile(profile: Profile, overwrite: bool = False, directory: Path | None = None) -> Path:
    path = profile_path(profile.id, directory)
    if path.exists() and not overwrite:
        raise FileExistsError(f"{path.name} already exists")
    path.write_text(to_yaml(profile), encoding="utf-8")
    return path


def set_cadence(profile_id: str, cadence: str, days: int | None = None, directory: Path | None = None) -> Profile:
    """How often the schedule runs it: daily, weekly, or custom every `days` days. Not part of the fingerprint, so
    the approved plan stays approved. Raises ValueError for a custom cadence without a valid number of days."""
    data = load_profile(profile_id, directory).model_dump(mode="json", exclude={"fingerprint"})
    data.update(cadence=cadence, cadence_days=days)
    result = profile_check(data)
    if not result.ok:
        raise ValueError("; ".join(result.errors))
    save_profile(result.profile, overwrite=True, directory=directory)
    return result.profile


def set_schedule(profile_id: str, on: bool, directory: Path | None = None) -> Profile:
    profile = load_profile(profile_id, directory)
    profile.schedule_on = on
    save_profile(profile, overwrite=True, directory=directory)
    return profile


def delete_profile(profile_id: str, storage=None, directory: Path | None = None) -> dict[str, int]:
    """Delete a topic profile: its YAML file, plans, runs, summaries, ratings and dry run results.

    Fetched items and chunks stay: they are a cache shared by every topic profile. Refuses (ValueError) while a run
    or a dry run of the profile is going. Returns how many runs and summaries were removed.
    """
    from . import checkpoint, dry_run
    from .runner import active_run
    from .schemas import (KV, Alert, Branch, Claim, Digest, Feedback, PreferenceWeight, ReviewCase, Run,
                          SearchPlan, Theme, TraceRecord)
    from .storage import get_storage

    path = profile_path(profile_id, directory)
    if not path.exists():
        raise FileNotFoundError(f"{path.name} does not exist")
    st = storage or get_storage()
    if active_run(profile_id, st):
        raise ValueError("A run of this topic profile is going. Wait for it to finish, then delete it.")
    current = dry_run._runs.get(profile_id)
    if current is not None and current.status == "running":
        raise ValueError("A dry run of this topic profile is going. Wait for it to finish, then delete it.")
    run_ids = [r.run_id for r in st.find(Run, profile_id=profile_id)]
    digest_ids = [d.digest_id for d in st.find(Digest, profile_id=profile_id)]
    with st.transaction():
        st.delete_where(Claim, digest_id=digest_ids)
        for cls in (Branch, TraceRecord, Alert):
            st.delete_where(cls, run_id=run_ids)
        for cls in (Digest, Theme, ReviewCase, Feedback, PreferenceWeight, SearchPlan, Run):
            st.delete_where(cls, profile_id=profile_id)
        for key in [dry_run._key(profile_id), *(checkpoint._key(r) for r in run_ids),
                    *(f"rss_failures:{r}" for r in run_ids)]:
            st.delete(KV, key)
    dry_run._runs.pop(profile_id, None)
    path.unlink()
    return {"runs": len(run_ids), "summaries": len(digest_ids)}
