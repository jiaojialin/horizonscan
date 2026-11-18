"""Topic profile to search plan: terms and field qualifiers per source, the metadata
filter and the feed list. The user confirms the plan once; it is stored with the
profile's fingerprint, so a changed profile needs a new confirmation.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field

from ..ingestion.sources import default_feeds
from ..llm import LLM, LLMError, get_llm
from ..observability.alerts import alert
from ..schemas import Profile, SearchPlan, SourceQuery
from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan.search_plan")

# Field qualifiers each source accepts. The planner may only use these.
ALLOWED_QUALIFIERS: dict[str, list[str]] = {
    "arxiv": ["categories", "expansions"],
    "semantic_scholar": ["fieldsOfStudy", "expansions"],
    "github": ["language", "min_stars", "expansions"],
    "openreview": ["expansions"],
    "huggingface": ["expansions"],
    "hackernews": ["expansions"],
    "youtube": ["expansions"],
    "rss": [],
    "arena": [],
    "artificial_analysis": [],
    "anthropic": [],
}
ARXIV_CATEGORIES = ["cs.AI", "cs.CL", "cs.LG", "cs.MA", "cs.CV", "cs.IR", "cs.RO", "cs.SE", "stat.ML"]


class Qualifier(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    value: str


class PlannedQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str
    terms: list[str] = Field(description="2 to 6 search terms or short phrases for this source")
    qualifiers: list[Qualifier] = Field(default_factory=list)


class PlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    queries: list[PlannedQuery]
    arxiv_feed_categories: list[str] = Field(description="arXiv categories whose RSS feeds match the topic")
    rationale: str = Field(description="one or two sentences on the choices")


SYSTEM = """You are the Retrieval Planner of HorizonScan, a research digest system.
Turn a topic profile into a search plan: for each listed source, 2 to 6 search terms that will
find new items on the topic, and only the field qualifiers allowed for that source.
Terms should cover the vocabulary that papers, repos, model cards and news posts actually use
(papers rarely use the same words as a profile). Respect the exclude terms.
Do not invent sources, feed URLs or qualifier names."""


def _prompt(profile: Profile) -> str:
    allowed = {s: ALLOWED_QUALIFIERS[s] for s in profile.sources}
    return (
        f"Topic profile:\nname: {profile.name}\nscope: {profile.scope}\ninclude: {profile.include}\n"
        f"exclude: {profile.exclude}\nsources: {profile.sources}\n\n"
        f"Allowed qualifiers per source: {allowed}\n"
        f"arXiv categories to choose from: {ARXIV_CATEGORIES}\n"
        "The 'expansions' qualifier is a comma-separated list of extra terms used only when a "
        "source returns too few results. 'categories' for arxiv is a comma-separated list. "
        "'min_stars' for github is an integer as text."
    )


def deterministic_plan(profile: Profile) -> PlanDraft:
    """Plan without an LLM: the include terms everywhere. Used when the planner is unavailable."""
    terms = list(profile.include)[:6] or [profile.name]
    qs = [PlannedQuery(source=s, terms=terms) for s in profile.sources]
    for q in qs:
        if q.source == "arxiv":
            q.qualifiers = [Qualifier(key="categories", value="cs.AI,cs.CL,cs.LG")]
    return PlanDraft(queries=qs, arxiv_feed_categories=["cs.AI", "cs.CL", "cs.LG"],
                     rationale="Default plan: the profile's include terms for every source.")


def sanitise(draft: PlanDraft, profile: Profile) -> PlanDraft:
    """Keep only listed sources, allowed qualifiers and known categories."""
    queries = []
    by_source = {q.source: q for q in draft.queries if q.source in profile.sources}
    for s in profile.sources:
        q = by_source.get(s) or PlannedQuery(source=s, terms=list(profile.include)[:6] or [profile.name])
        q.terms = [t.strip() for t in q.terms if t and t.strip()][:6] or list(profile.include)[:6] or [profile.name]
        q.qualifiers = [x for x in q.qualifiers if x.key in ALLOWED_QUALIFIERS.get(s, [])]
        for x in q.qualifiers:
            if x.key == "categories":
                x.value = ",".join(c for c in x.value.replace(" ", "").split(",") if c in ARXIV_CATEGORIES)
        queries.append(q)
    cats = [c for c in draft.arxiv_feed_categories if c in ARXIV_CATEGORIES][:4] or ["cs.AI"]
    return PlanDraft(queries=queries, arxiv_feed_categories=cats, rationale=draft.rationale)


def make_plan(profile: Profile, llm: LLM | None = None, storage: Storage | None = None,
              use_llm: bool = True) -> SearchPlan:
    """Draft a plan for the user to approve."""
    storage = storage or get_storage()
    draft = None
    if use_llm:
        try:
            draft = (llm or get_llm()).call(
                "retrieval_planner", _prompt(profile), system=SYSTEM, schema=PlanDraft,
                step="search_plan", max_tokens=4000,
            ).parsed
        except LLMError as exc:
            log.warning("planner unavailable, using the default plan: %s", exc)
            alert(None, "schema_failure", f"search plan for {profile.id}: {exc}", storage)
        except Exception as exc:  # noqa: BLE001 - e.g. no API key yet
            log.warning("planner unavailable, using the default plan: %s", exc)
    draft = sanitise(draft or deterministic_plan(profile), profile)
    feeds = []
    if "rss" in profile.sources:
        feeds = [u for u, _ in default_feeds(draft.arxiv_feed_categories)] + list(profile.feeds)
    plan = SearchPlan(
        profile_id=profile.id, fingerprint=profile.fingerprint,
        queries=[SourceQuery(source=q.source, terms=q.terms, qualifiers={x.key: x.value for x in q.qualifiers})
                 for q in draft.queries],
        metadata_filter={"topic": profile.id, "window_days": profile.window_days,
                         "exclude": profile.exclude, "rationale": draft.rationale},
        feeds=list(dict.fromkeys(feeds)),
    )
    storage.put(plan)
    return plan


def latest_plan(profile_id: str, storage: Storage | None = None) -> SearchPlan | None:
    plans = (storage or get_storage()).find(SearchPlan, profile_id=profile_id, order_by="created_at", desc=True,
                                            limit=1)
    return plans[0] if plans else None


def approved_plan(profile: Profile, storage: Storage | None = None) -> SearchPlan | None:
    """The approved plan whose fingerprint matches the profile as it is now, or None."""
    plans = (storage or get_storage()).find(SearchPlan, profile_id=profile.id, status="approved",
                                            order_by="created_at", desc=True)
    for p in plans:
        if p.fingerprint == profile.fingerprint:
            return p
    return None


def decide(plan_id: str, approve: bool, storage: Storage | None = None) -> SearchPlan:
    storage = storage or get_storage()
    plan = storage.get(SearchPlan, plan_id)
    if plan is None:
        raise KeyError(plan_id)
    plan.status = "approved" if approve else "rejected"
    plan.approved_at = datetime.now(timezone.utc) if approve else None
    storage.put(plan)
    return plan


def plan_status(profile: Profile, storage: Storage | None = None) -> str:
    """approved, needs approval, changed since approval, or no plan."""
    storage = storage or get_storage()
    if approved_plan(profile, storage):
        return "approved"
    latest = latest_plan(profile.id, storage)
    if latest is None:
        return "no plan"
    if latest.status == "approved" and latest.fingerprint != profile.fingerprint:
        return "changed since approval"
    if latest.status == "rejected":
        return "rejected"
    return "needs approval" if latest.fingerprint == profile.fingerprint else "changed since approval"

