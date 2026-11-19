"""Load, validate and fingerprint topic profiles (one YAML file per topic)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import ValidationError

from .config import profiles_dir
from .schemas import Cadence, Profile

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
    order = ["id", "name", "scope", "include", "exclude", "sources", "feeds", "window_days",
             "cadence", "notify", "schedule_on"]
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


def set_cadence(profile_id: str, cadence: str, directory: Path | None = None) -> Profile:
    """How often the schedule runs it. Not part of the fingerprint, so the approved plan stays approved."""
    profile = load_profile(profile_id, directory)
    profile.cadence = Cadence(cadence)
    save_profile(profile, overwrite=True, directory=directory)
    return profile


def set_schedule(profile_id: str, on: bool, directory: Path | None = None) -> Profile:
    profile = load_profile(profile_id, directory)
    profile.schedule_on = on
    save_profile(profile, overwrite=True, directory=directory)
    return profile
