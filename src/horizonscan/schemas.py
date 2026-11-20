"""Pydantic models for every record and handoff (plan section 6, "Data model").

Each record is also a SQLite table with the same name (see storage.py). Chunks are
also stored in ChromaDB under the same chunk_id.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

from .config import ALL_SOURCES


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Record(BaseModel):
    """Base for stored records. The first field is the primary key."""

    model_config = ConfigDict(extra="forbid", validate_assignment=False)

    @classmethod
    def pk(cls) -> str:
        return next(iter(cls.model_fields))


# ---------------------------------------------------------------- profiles

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class Cadence(str, Enum):
    daily = "daily"
    weekly = "weekly"
    custom = "custom"  # every cadence_days days


MAX_CADENCE_DAYS = 365


class Profile(Record):
    id: str
    name: str
    scope: str
    include: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=lambda: list(ALL_SOURCES))
    feeds: list[str] = Field(default_factory=list)
    first_run_window_days: int = 30  # how far back the first run of each version of the plan looks
    cadence: Cadence = Cadence.weekly
    cadence_days: int | None = Field(default=None, validate_default=True)  # only with cadence: custom
    notify: str | None = None
    schedule_on: bool = True
    fingerprint: str = ""

    @model_validator(mode="before")
    @classmethod
    def _legacy_names(cls, data: Any) -> Any:
        """Files written before the rename say window_days; read it as first_run_window_days."""
        if isinstance(data, dict) and "window_days" in data:
            data = dict(data)
            old = data.pop("window_days")
            data.setdefault("first_run_window_days", old)
        return data

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _ID_RE.match(v):
            raise ValueError("id must be lowercase letters, digits and dashes (2-63 characters)")
        return v

    @field_validator("scope")
    @classmethod
    def _scope(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("a topic must name a scope")
        return v.strip()

    @field_validator("first_run_window_days")
    @classmethod
    def _window(cls, v: int) -> int:
        if v is None or v < 1 or v > 365:
            raise ValueError("a topic must set how far back a first run looks: 1 to 365 days")
        return v

    @field_validator("cadence_days")
    @classmethod
    def _cadence_days(cls, v: int | None, info: ValidationInfo) -> int | None:
        if info.data.get("cadence") != Cadence.custom:
            return None  # daily and weekly have a fixed interval
        if v is None or not 1 <= v <= MAX_CADENCE_DAYS:
            raise ValueError(f"with cadence custom, set cadence_days: the days between runs (1 to {MAX_CADENCE_DAYS})")
        return v

    @property
    def interval_days(self) -> int:
        """Days between scheduled runs."""
        return {Cadence.daily: 1, Cadence.weekly: 7}.get(self.cadence, self.cadence_days or 7)

    @property
    def cadence_label(self) -> str:
        if self.cadence != Cadence.custom:
            return self.cadence.value
        return "daily" if self.interval_days == 1 else f"every {self.interval_days} days"

    @field_validator("sources")
    @classmethod
    def _sources(cls, v: list[str]) -> list[str]:
        bad = [s for s in v if s not in ALL_SOURCES]
        if bad:
            raise ValueError(f"unknown sources: {', '.join(bad)}. Allowed: {', '.join(ALL_SOURCES)}")
        if not v:
            raise ValueError("a topic must use at least one source")
        return list(dict.fromkeys(v))

    @field_validator("feeds")
    @classmethod
    def _feeds(cls, v: list[str]) -> list[str]:
        for url in v:
            if not re.match(r"^https?://", url):
                raise ValueError(f"feed URL must start with http:// or https://: {url}")
        return v

    @field_validator("notify")
    @classmethod
    def _notify(cls, v: str | None) -> str | None:
        if v and not _EMAIL_RE.match(v):
            raise ValueError(f"notify must be an email address: {v}")
        return v or None

    def compute_fingerprint(self) -> str:
        """Hash of every field that changes what a run fetches."""
        payload = self.model_dump(
            mode="json", exclude={"fingerprint", "schedule_on", "notify", "cadence", "cadence_days", "name"}
        )
        payload["window_days"] = payload.pop("first_run_window_days")  # the old name, so fingerprints stay the same
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]

    @model_validator(mode="after")
    def _fp(self) -> "Profile":
        self.fingerprint = self.compute_fingerprint()
        return self


class SourceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str
    terms: list[str] = Field(default_factory=list)
    qualifiers: dict[str, str] = Field(default_factory=dict)


class SearchPlan(Record):
    plan_id: str = Field(default_factory=lambda: new_id("plan"))
    profile_id: str
    fingerprint: str
    queries: list[SourceQuery] = Field(default_factory=list)
    metadata_filter: dict[str, Any] = Field(default_factory=dict)
    feeds: list[str] = Field(default_factory=list)
    status: Literal["draft", "approved", "rejected"] = "draft"
    origin: Literal["planner", "default", "edited"] = "planner"  # who wrote the current terms
    created_at: datetime = Field(default_factory=now)
    edited_at: datetime | None = None
    approved_at: datetime | None = None
    version: int | None = None  # set on approval (versions.register): same content, same version

    def query_for(self, source: str) -> SourceQuery | None:
        return next((q for q in self.queries if q.source == source), None)


# ---------------------------------------------------------------- runs

RunStatus = Literal[
    "queued", "running", "delivered", "held_for_review", "fallback", "no_new_findings", "failed"
]


class Run(Record):
    run_id: str = Field(default_factory=lambda: new_id("run"))
    profile_id: str
    started_at: datetime = Field(default_factory=now)
    ended_at: datetime | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None
    status: RunStatus = "queued"
    stage: str = "queued"
    llm_calls: int = 0
    tokens: int = 0
    mode: Literal["full", "rag_single", "prompt_only"] = "full"
    failed_sources: list[str] = Field(default_factory=list)
    item_counts: dict[str, int] = Field(default_factory=dict)
    error: str | None = None
    resumed_from: str | None = None  # the failed run this one resumes (its saved harvest is reused)
    plan_id: str | None = None  # the approved plan it searched with
    profile_version: int | None = None  # that plan's version (versions.py); None for runs from before versions
    reused_sources: list[str] = Field(default_factory=list)  # sources read from that saved harvest


SourceType = Literal[
    "paper", "repo", "model", "dataset", "announcement", "news", "leaderboard", "discussion", "video"
]


class Item(Record):
    item_id: str  # source plus native ID, e.g. arxiv:2511.01234
    source: str
    source_type: SourceType
    url: str
    title: str
    authors: list[str] = Field(default_factory=list)  # or organization
    published_at: datetime | None = None
    summary: str = ""
    text: str = ""  # full text when available (not stored in SQLite)
    sections: list[tuple[str, str]] = Field(default_factory=list)  # (section, text)
    linked_item_ids: list[str] = Field(default_factory=list)
    run_id: str | None = None
    feed: str | None = None  # source feed, used by preference weights
    parse_method: str | None = None  # arxiv_html, docling, abstract_only, feed, api
    profile_runs: dict[str, str] = Field(default_factory=dict)  # profile_id -> first run that saw it
    extra: dict[str, Any] = Field(default_factory=dict)

    @property
    def citable(self) -> bool:
        """Discussion threads and videos are attention signals; claims are never grounded in them."""
        return self.source_type not in ("discussion", "video")


class Chunk(Record):
    chunk_id: str  # item_id plus index
    item_id: str
    text: str
    section: str = "body"
    source: str = ""
    source_type: str = ""
    published_at: datetime | None = None
    theme_id: str | None = None
    held_back: bool = False
    holdback_reason: str | None = None
    run_id: str | None = None
    feed: str | None = None
    title: str = ""
    url: str = ""


class Theme(Record):
    record_id: str = ""  # run_id:theme_id; a theme ID carries across runs, a record does not
    theme_id: str
    run_id: str
    profile_id: str = ""
    label: str = ""
    item_ids: list[str] = Field(default_factory=list)
    size: int = 0
    growth: int = 0
    is_new: bool = True
    centre: list[float] = Field(default_factory=list)

    @model_validator(mode="after")
    def _record_id(self) -> "Theme":
        if not self.record_id:
            self.record_id = f"{self.run_id}:{self.theme_id}"
        return self


class Branch(Record):
    node_id: str = Field(default_factory=lambda: new_id("node"))
    parent_id: str | None = None
    run_id: str
    depth: int
    content: dict[str, Any] = Field(default_factory=dict)
    scores: dict[str, float] = Field(default_factory=dict)
    total_score: float | None = None
    citation_density: float = 0.0
    status: Literal["active", "pruned", "selected"] = "active"
    prune_reason: str | None = None
    created_at: datetime = Field(default_factory=now)


class Claim(Record):
    claim_id: str = Field(default_factory=lambda: new_id("claim"))
    digest_id: str = ""
    theme_id: str | None = None
    text: str
    chunk_ids: list[str] = Field(default_factory=list)
    numbers: list[str] = Field(default_factory=list)
    single_source: bool = False
    new_best_claim: bool = False
    check_result: Literal["pending", "passed", "dropped", "reworded"] = "pending"
    check_note: str | None = None


class TechEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    kind: Literal["model", "method", "benchmark", "tool", "dataset", "product", "other"] = "other"
    item_ids: list[str] = Field(default_factory=list)


class DigestTheme(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme_id: str
    label: str
    size: int
    growth: int
    is_new: bool = False


DigestStatus = Literal["delivered", "held_for_review", "fallback", "no_new_findings", "failed", "rejected"]


class Digest(Record):
    digest_id: str = Field(default_factory=lambda: new_id("digest"))
    run_id: str
    profile_id: str
    status: DigestStatus = "delivered"
    summary: str = ""
    themes: list[DigestTheme] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    technology_map: list[TechEntry] = Field(default_factory=list)
    theme_summaries: dict[str, str] = Field(default_factory=dict)
    dropped_themes: list[str] = Field(default_factory=list)
    failed_sources: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    unverified: bool = False
    fallback_items: list[dict[str, Any]] = Field(default_factory=list)
    markdown_path: str | None = None
    report_path: str | None = None
    created_at: datetime = Field(default_factory=now)

    @property
    def is_summary(self) -> bool:
        """A failed run writes a record only to report the failure (email, run report); it has no summary."""
        return self.status != "failed"


class TraceRecord(Record):
    trace_id: str = Field(default_factory=lambda: new_id("trace"))
    run_id: str | None
    step: str
    agent: str
    input_ids: list[str] = Field(default_factory=list)
    output_ids: list[str] = Field(default_factory=list)
    chunk_ids: list[str] = Field(default_factory=list)
    scores: dict[str, Any] = Field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    model: str | None = None
    detail: str | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=now)


ReviewTrigger = Literal[
    "no_branch_passed",
    "relevance_gate_failed",
    "near_threshold",
    "critic_code_disagree",
    "single_source_best",
    "held_back_chunk",
    "plan_change",
]


class ReviewCase(Record):
    case_id: str = Field(default_factory=lambda: new_id("case"))
    run_id: str
    profile_id: str = ""
    trigger: ReviewTrigger
    target_id: str
    summary: str = ""
    context: dict[str, Any] = Field(default_factory=dict)
    decision: str | None = None  # approve, edit, reject, keep, remove, drop, widen, skip
    edit: str | None = None
    created_at: datetime = Field(default_factory=now)
    decided_at: datetime | None = None


class Feedback(Record):
    feedback_id: str = Field(default_factory=lambda: new_id("fb"))
    run_id: str
    profile_id: str = ""
    target_id: str
    rating: Literal["relevant", "not_relevant", "noise"]
    note: str | None = None
    source_feed: str | None = None
    theme_id: str | None = None
    applied: bool = False
    created_at: datetime = Field(default_factory=now)


class PreferenceWeight(Record):
    weight_id: str  # profile_id|kind|key
    profile_id: str
    kind: Literal["feed", "theme"]
    key: str
    weight: float = 1.0
    updated_at: datetime = Field(default_factory=now)


AlertKind = Literal[
    "source_failure", "budget_hit", "schema_failure", "unconfirmed_plan", "gate_failed",
    "fallback", "run_failed", "feed_check", "email",
]


class Alert(Record):
    alert_id: str = Field(default_factory=lambda: new_id("alert"))
    run_id: str | None
    kind: AlertKind
    message: str
    created_at: datetime = Field(default_factory=now)


class KV(Record):
    """Small key-value state, such as the previous Anthropic sitemap."""

    key: str
    value: Any = None
    updated_at: datetime = Field(default_factory=now)


ALL_RECORDS: list[type[Record]] = [
    Profile, SearchPlan, Run, Item, Chunk, Theme, Branch, Claim, Digest,
    TraceRecord, ReviewCase, Feedback, PreferenceWeight, Alert, KV,
]
