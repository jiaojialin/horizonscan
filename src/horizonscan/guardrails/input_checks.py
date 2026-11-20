"""Input checks: a profile must name a scope and a time window, and a run needs an
approved search plan whose fingerprint matches the profile as it is now."""
from __future__ import annotations

from ..config import missing_required_keys
from ..retrieval.search_plan import approved_plan
from ..schemas import Profile, SearchPlan
from ..storage import Storage


class InputCheckError(RuntimeError):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def check_profile(profile: Profile) -> None:
    if not profile.scope.strip():
        raise InputCheckError("schema_failure", "the topic profile has no scope")
    if not profile.first_run_window_days:
        raise InputCheckError("schema_failure", "the topic profile has no time window")


def check_plan(profile: Profile, storage: Storage) -> SearchPlan:
    plan = approved_plan(profile, storage)
    if plan is None:
        raise InputCheckError(
            "unconfirmed_plan",
            f"profile '{profile.id}' has no approved search plan for its current version. "
            "Open the Topic Profiles page, click Make plan, then Approve.",
        )
    return plan


def check_keys() -> None:
    missing = missing_required_keys()
    if missing:
        raise InputCheckError("schema_failure", f"required keys are not set: {', '.join(missing)}")
