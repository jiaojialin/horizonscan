"""Load, validate and fingerprint topic profiles (one YAML file per topic)."""
from __future__ import annotations

import difflib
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


LEGACY_KEYS = ("window_days",)  # the old name of first_run_window_days; still read, written under the new name


def profile_check(text_or_data: str | dict) -> CheckResult:
    """Parse YAML and validate it against the Profile schema. Rejects no scope / no window."""
    try:
        data = yaml.safe_load(text_or_data) if isinstance(text_or_data, str) else dict(text_or_data)
    except yaml.YAMLError as exc:
        return CheckResult(False, None, [_yaml_error(exc)])
    if not isinstance(data, dict):
        return CheckResult(False, None, ["a topic profile must be a YAML mapping of keys to values, "
                                         "one per line, like 'name: My topic'"])
    errors = []
    allowed = [k for k in Profile.model_fields if k != "fingerprint"]
    for key in data:
        if key not in ("fingerprint", *LEGACY_KEYS) and key not in allowed:
            close = difflib.get_close_matches(str(key), allowed, n=1)
            errors.append(f"{key}: unknown key" + (f" (did you mean '{close[0]}'?)" if close else "")
                          + f". Allowed keys: {', '.join(allowed)}")
    if not data.get("scope"):
        errors.append("scope: a topic profile must name a scope")
    if data.get("first_run_window_days", data.get("window_days")) in (None, ""):
        errors.append("first_run_window_days: a topic profile must set how far back a first run looks")
    data.pop("fingerprint", None)
    try:
        profile = Profile.model_validate(data)
    except ValidationError as exc:
        for err in exc.errors():
            if err["type"] == "extra_forbidden":
                continue  # reported above, with the allowed keys
            loc = ".".join(str(p) for p in err["loc"]) or "profile"
            msg = f"{loc}: {err['msg'].removeprefix('Value error, ')}"
            if msg not in errors:
                errors.append(msg)
        return CheckResult(False, None, errors)
    if errors:
        return CheckResult(False, None, errors)
    return CheckResult(True, profile, [])


def _yaml_error(exc: yaml.YAMLError) -> str:
    """A YAML syntax error as one line a person can act on: where it is and what is wrong."""
    mark = getattr(exc, "problem_mark", None)
    problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
    where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
    tip = ""
    if "mapping values are not allowed" in problem:
        tip = (" (check the indentation: top-level keys start at the left edge; and put a value with a colon "
               "in it, like 'Note: ...', in quotes)")
    elif "\\t" in problem:  # PyYAML names a tab as '\t'
        tip = " (use spaces, not tabs, to indent)"
    elif "expected <block end>" in problem or "did not find expected" in problem:
        tip = " (check the indentation, and that list items start with '- ')"
    return f"not valid YAML{where}: {problem}{tip}"


def to_yaml(profile: Profile) -> str:
    data = profile.model_dump(mode="json", exclude={"fingerprint"})
    if data.get("cadence_days") is None:
        data.pop("cadence_days", None)  # only custom cadences have it
    order = ["id", "name", "scope", "include", "exclude", "sources", "feeds", "first_run_window_days",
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


def clone_id(profile_id: str, directory: Path | None = None) -> str:
    """A free id for a copy: <id>-copy, then <id>-copy-2, -copy-3, ... (kept within the 63-character limit)."""
    for n in range(1, 1000):
        tail = "-copy" if n == 1 else f"-copy-{n}"
        candidate = profile_id[:63 - len(tail)].rstrip("-") + tail
        if not profile_path(candidate, directory).exists():
            return candidate
    raise ValueError(f"no free id for a copy of {profile_id}")


def clone_profile(profile_id: str, storage=None, directory: Path | None = None):
    """Copy a topic profile and its current plan; runs, summaries and ratings stay with the original.

    The copy gets a new id (clone_id) and "(copy)" after its name, and its schedule starts off. The plan is
    copied only when it still matches the profile (approved, or waiting for approval); the copy waits for your
    approval, since approving is a decision about the new profile. Returns (profile, plan or None).
    """
    from .retrieval.search_plan import approved_plan, latest_plan
    from .schemas import SearchPlan, new_id, now
    from .storage import get_storage

    st = storage or get_storage()
    src = load_profile(profile_id, directory)
    data = src.model_dump(mode="json", exclude={"fingerprint"})
    data.update(id=clone_id(src.id, directory), name=f"{src.name} (copy)", schedule_on=False)
    copy = Profile.model_validate(data)
    save_profile(copy, directory=directory)
    plan = approved_plan(src, st)
    if plan is None:
        latest = latest_plan(src.id, st)
        plan = latest if latest and latest.status == "draft" and latest.fingerprint == src.fingerprint else None
    if plan is None:
        return copy, None
    cloned = SearchPlan.model_validate({
        **plan.model_dump(mode="json"), "plan_id": new_id("plan"), "profile_id": copy.id,
        "fingerprint": copy.fingerprint, "status": "draft", "created_at": now().isoformat(), "approved_at": None})
    st.put(cloned)
    return copy, cloned


def delete_profile(profile_id: str, storage=None, directory: Path | None = None) -> dict[str, int]:
    """Delete a topic profile: its YAML file, plans, runs, summaries, ratings and dry run results.

    Fetched items and chunks stay: they are a cache shared by every topic profile. Refuses (ValueError) while a run
    or a dry run of the profile is going. Returns how many runs and summaries were removed.
    """
    from . import checkpoint, dry_run, versions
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
        for key in [dry_run._key(profile_id), versions.kv_key(profile_id), *(checkpoint._key(r) for r in run_ids),
                    *(f"rss_failures:{r}" for r in run_ids)]:
            st.delete(KV, key)
    dry_run._runs.pop(profile_id, None)
    path.unlink()
    return {"runs": len(run_ids), "summaries": len(digest_ids)}
