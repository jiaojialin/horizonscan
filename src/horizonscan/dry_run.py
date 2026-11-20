"""Dry run: try a search plan before approving it, without doing anything real.

What runs for real (read-only): the harvest step, so every source is queried with the plan's terms,
qualifiers and feeds over the run's time window, the same way a run does (query expansion, polite
fetching, robots.txt). Plan problems show up here: a source that fails or needs a key, terms that find
nothing, results that are off the topic.

What does not run: parsing, chunking, indexing, clustering, the Claude calls (Thought Generator,
Critic), the digest and the email. The dry run lists them, with what they would need.

Nothing real changes. The harvest runs against a throwaway database in a temporary folder, so the
index, run history, alerts, page cache and the sitemap and leaderboard baselines that decide what is
new next time are untouched. The only thing kept is the dry run's own per-source result (one record,
dryrun:<profile id>), so the next dry run can reuse it: sources that were ok or found nothing, with
the same terms, qualifiers and feeds, within dry_run.reuse_hours, are not searched again; failed,
skipped, changed and unchecked sources are. "Dry run all" searches every source again. With a Gemini key it also embeds item titles and abstracts (a few cents
at most) to estimate how many look on the topic; that is a rough guide, not the run's relevance gate,
which scores chunks.
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from .config import get_config, get_secret, missing_required_keys, smtp_configured, source_available
from .schemas import Item, Profile, Run, SearchPlan
from .ingestion.http import PROGRESS, REQUEST_LOG
from .storage import Storage, get_storage, use_storage



@dataclass
class SourceCheck:
    source: str
    status: str = "waiting"  # waiting, running, ok, empty, failed, skipped
    items: int = 0
    expanded: bool = False
    on_topic: int | None = None
    samples: list[dict] = field(default_factory=list)  # title, url, similarity
    error: str = ""
    seconds: float = 0.0
    checked_at: str = ""  # ISO time this source was searched
    reused: bool = False  # taken from an earlier dry run, not searched this time
    sig: str = ""  # the plan's query for this source when it was searched
    terms: list[str] = field(default_factory=list)  # the plan's terms and qualifiers used
    qualifiers: dict = field(default_factory=dict)
    requests: list[dict] = field(default_factory=list)  # what was sent: url, params (secrets masked), kind
    on_topic_items: list[dict] = field(default_factory=list)  # title, url, similarity
    off_topic_items: list[dict] = field(default_factory=list)
    item_list: list[dict] = field(default_factory=list)  # title, url: everything found (capped)
    note: str = ""  # while searching: what the source is doing now (waiting its turn, retrying after a 429, ...)


SAVED_FIELDS = ("status", "items", "expanded", "on_topic", "samples", "error", "seconds", "checked_at", "sig",
                "terms", "qualifiers", "requests", "on_topic_items", "off_topic_items", "item_list")
MAX_LISTED = 40  # items listed per source and per on/off-topic group


REUSABLE = ("ok", "empty")


def query_signature(plan: SearchPlan, source: str) -> str:
    """What a source's search depends on in the plan: its terms and qualifiers (and the feeds, for rss)."""
    q = plan.query_for(source)
    body = {"terms": q.terms if q else [], "qualifiers": q.qualifiers if q else {}}
    if source == "rss":
        body["feeds"] = plan.feeds
    return hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def _key(profile_id: str) -> str:
    return f"dryrun:{profile_id}"


def save_results(profile_id: str, out: "DryRun", storage: Storage | None = None) -> None:
    """Keep each source's result, so the next dry run only searches what needs it."""
    fields = SAVED_FIELDS
    (storage or get_storage()).kv_set(_key(profile_id), {
        "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "window_start": out.window_start.isoformat(), "window_end": out.window_end.isoformat(),
        "first_run": out.first_run, "gate": out.gate,
        "sources": {c.source: {f: getattr(c, f) for f in fields} for c in out.sources
                    if c.status not in ("waiting", "running")}})


def saved_results(profile_id: str, storage: Storage | None = None) -> dict:
    return (storage or get_storage()).kv_get(_key(profile_id), {}) or {}


def plan_checks(profile: Profile, plan: SearchPlan, rerun_all: bool = False,
                now: datetime | None = None) -> list[SourceCheck]:
    """One check per source: an earlier result reused where it still applies, else waiting to be searched."""
    now = now or datetime.now(timezone.utc)
    max_age = timedelta(hours=float(get_config().dry_run["reuse_hours"]))
    previous = {} if rerun_all else saved_results(profile.id).get("sources", {})
    checks = []
    for source in profile.sources:
        sig = query_signature(plan, source)
        prev = previous.get(source)
        fresh = False
        if prev and prev.get("status") in REUSABLE and prev.get("sig") == sig and prev.get("checked_at"):
            fresh = now - datetime.fromisoformat(prev["checked_at"]) <= max_age
        if fresh:
            checks.append(SourceCheck(source, **{k: prev[k] for k in SAVED_FIELDS if k in prev}, reused=True))
        else:
            checks.append(SourceCheck(source, sig=sig))
    return checks


@dataclass
class DryRun:
    profile_id: str
    window_start: datetime
    window_end: datetime
    first_run: bool
    sources: list[SourceCheck]
    checks: list[tuple[str, str]] = field(default_factory=list)  # (ok|warn|bad, text)
    later: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # plan edits that were not kept for this dry run
    status: str = "running"  # running, done, failed
    error: str = ""
    started: float = field(default_factory=time.monotonic)
    seconds: float = 0.0
    # The on-topic threshold is the run's relevance gate, from config, so reused results keep the same
    # meaning even when nothing new is embedded in this dry run.
    gate: float = field(default_factory=lambda: float(get_config().retrieval["relevance_gate"]))

    @property
    def total(self) -> int:
        return sum(s.items for s in self.sources)

    @property
    def reused(self) -> list[str]:
        return [s.source for s in self.sources if s.reused]


def run_window(profile: Profile, storage: Storage | None = None, now: datetime | None = None,
               plan: SearchPlan | None = None) -> tuple[datetime, datetime, bool]:
    """The window a real run with this plan would use (as Pipeline.window_for): the first run of a plan version looks
    back first_run_window_days, later runs of it start where the last one ended. A plan as shown with unsaved edits
    is not a version yet, so it gets the first-run window. `plan` defaults to the approved plan."""
    from . import versions
    from .retrieval.search_plan import approved_plan

    storage = storage or get_storage()
    plan = plan if plan is not None else approved_plan(profile, storage)
    start, end, first, _ = versions.window(profile, plan, storage, now)
    return start, end, first


def readiness(profile: Profile) -> list[tuple[str, str]]:
    """What a real run would need, beyond the plan."""
    checks = []
    missing = missing_required_keys()
    checks.append(("bad", f"A real run is blocked until these keys are set: {', '.join(missing)}.") if missing
                  else ("ok", "Required keys are set (Claude and Gemini)."))
    skipped = [s for s in profile.sources if not source_available(s)]
    if skipped:
        checks.append(("warn", f"Skipped for a missing key: {', '.join(skipped)} (set it on the Settings page)."))
    if profile.notify and smtp_configured():
        checks.append(("ok", f"The digest email would go to {profile.notify}."))
    elif profile.notify:
        checks.append(("warn", "No email would be sent: SMTP is not set up. The digest is still on the Summary page."))
    else:
        checks.append(("warn", "No notify address in the topic, so no email. The digest is still on the Summary page."))
    if not get_secret("SEMANTIC_SCHOLAR_API_KEY") and "semantic_scholar" in profile.sources:
        checks.append(("warn", "Semantic Scholar without a key is slow and often refused (429); a free key helps."))
    return checks


def later_steps() -> list[str]:
    cfg = get_config()
    return [
        "Parse papers (Docling, or the abstract when a PDF cannot be parsed), chunk and deduplicate.",
        "Hold back chunks with instruction-like or hidden text for your review.",
        "Embed and index the chunks (Gemini), then cluster them into themes (Claude Haiku names them).",
        "Retrieve evidence per theme and check it against the relevance gate.",
        f"Tree-of-Thought synthesis and the Critic (Claude Opus), within {cfg.tot['llm_call_budget']} "
        "Claude calls per digest.",
        "Check numbers and citations, write the digest and report, and send the email.",
    ]


class TopicScorer:
    """Scores one source's items against the topic as soon as that source finishes.

    The topic text is embedded once, on first use. Without a Gemini key (and no embedder given) it does
    nothing; after an error it stops trying and says why once.
    """

    def __init__(self, profile: Profile, embedder=None):
        self.profile, self.embedder = profile, embedder
        self.enabled = embedder is not None or bool(get_secret("GEMINI_API_KEY"))
        self.error = ""
        self._q = None

    def score(self, check: SourceCheck, items: list[Item], gate: float) -> None:
        if not (self.enabled and items) or self.error:
            return
        from .embeddings import get_embedder
        from .retrieval.planner import topic_query

        try:
            emb = self.embedder or get_embedder()
            if self._q is None:
                self._q = np.asarray(emb.embed_query(topic_query(self.profile)))
            docs = np.asarray(emb.embed_documents([f"{i.title}. {i.summary}"[:2000] for i in items]))
        except Exception as exc:  # noqa: BLE001 - the estimate is optional
            from .embeddings import EmbeddingQuotaError

            self.error = str(exc) if isinstance(exc, EmbeddingQuotaError) else type(exc).__name__
            return
        sims = {i.item_id: float(s) for i, s in zip(items, docs @ self._q)}
        ranked = sorted(items, key=lambda i: -sims[i.item_id])
        listed = lambda i: {"title": i.title, "url": i.url, "similarity": round(sims[i.item_id], 2)}  # noqa: E731
        check.on_topic = sum(1 for i in items if sims[i.item_id] >= gate)
        check.on_topic_items = [listed(i) for i in ranked if sims[i.item_id] >= gate][:MAX_LISTED]
        check.off_topic_items = [listed(i) for i in ranked if sims[i.item_id] < gate][:MAX_LISTED]
        check.samples = [listed(i) for i in ranked[:3]]


def dry_run(profile: Profile, plan: SearchPlan, clients: dict | None = None, embedder=None,
            progress: DryRun | None = None, rerun_all: bool = False) -> DryRun:
    """Harvest with the plan in a throwaway database and report per source.

    Never raises: any error, including in setup, ends the dry run as "failed", so a background dry
    run can never stay "running" and block the next one.
    """
    out = progress
    real = get_storage()  # the dry run's own results are kept here; the harvest uses a throwaway one
    try:
        if out is None:
            start, end, first = run_window(profile, plan=plan)
            out = DryRun(profile.id, start, end, first, plan_checks(profile, plan, rerun_all))
        _harvest(profile, plan, out, clients, embedder)
        out.status = "done"
        save_results(profile.id, out, real)
    except Exception as exc:  # noqa: BLE001 - shown on the page
        if out is None:
            out = DryRun(profile.id, datetime.now(timezone.utc), datetime.now(timezone.utc), True,
                         [SourceCheck(s) for s in profile.sources])
        out.status, out.error = "failed", f"{type(exc).__name__}: {str(exc)[:300]}"
        for check in out.sources:
            if check.status in ("waiting", "running"):
                check.status = "waiting"
    out.seconds = round(time.monotonic() - out.started, 1)
    return out


def _harvest(profile: Profile, plan: SearchPlan, out: DryRun, clients: dict | None, embedder) -> None:
    from .ingestion.worker import IngestResult, Worker
    from .retrieval.store import VectorStore

    start, end = out.window_start, out.window_end
    out.checks = readiness(profile)
    out.later = later_steps()
    by_source = {s.source: s for s in out.sources}
    with tempfile.TemporaryDirectory(prefix="horizonscan-dryrun-") as tmp:
        scratch = Storage(Path(tmp) / "dry.sqlite")
        try:
            with use_storage(scratch):
                worker = Worker(storage=scratch, store=VectorStore(Path(tmp) / "chroma"),
                                embedder=embedder, clients=clients)
                run = Run(profile_id=profile.id, window_start=start, window_end=end, status="running")
                scorer = TopicScorer(profile, embedder)

                def search(source: str) -> tuple[SourceCheck, list[Item]]:
                    """One source, in a worker thread (or inline); its row on the page updates as it goes."""
                    check = by_source[source]
                    check.status = "running"
                    check.sig = check.sig or query_signature(plan, source)
                    q = plan.query_for(source)
                    check.terms, check.qualifiers = (list(q.terms), dict(q.qualifiers)) if q else ([], {})
                    t0 = time.monotonic()
                    one = Profile.model_validate({**profile.model_dump(exclude={"fingerprint"}), "sources": [source]})
                    res = IngestResult()
                    sent: list[dict] = []
                    check.requests = sent  # filled as requests go, so the page shows them while it searches
                    check.note = "starting"
                    token = REQUEST_LOG.set(sent)  # per thread: each source lists only what it sent
                    watch = PROGRESS.set(lambda note: setattr(check, "note", note))
                    try:
                        got = worker.harvest(one, plan, run, start, end, res)
                    finally:
                        PROGRESS.reset(watch)
                        REQUEST_LOG.reset(token)
                        check.note = ""
                    check.requests = sent
                    check.seconds = round(time.monotonic() - t0, 1)
                    check.checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    if source in res.skipped_sources:
                        check.status, check.error = "skipped", "key missing"
                    elif source in res.failed_sources:
                        check.status, check.error = "failed", res.failed_sources[source]
                    else:
                        check.items = len(got)
                        check.expanded = source in res.expanded
                        check.status = "ok" if got else "empty"
                        check.samples = [{"title": i.title, "url": i.url} for i in got[:3]]
                        check.item_list = [{"title": i.title, "url": i.url} for i in got[:MAX_LISTED]]
                    return check, got

                # Sources are different sites and APIs, so they are checked in parallel, like a run's harvest
                # (ingestion.parallel_sources). The on-topic estimate runs in this thread, as each one finishes.
                pending = [s for s in profile.sources if not by_source[s].reused]
                workers = min(max(1, int(get_config().ingestion.get("parallel_sources", 1))), len(pending) or 1)
                if workers == 1:
                    for source in pending:
                        scorer.score(*search(source), out.gate)
                else:
                    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="dryrun") as pool:
                        futures = [pool.submit(contextvars.copy_context().run, search, s) for s in pending]
                        for f in as_completed(futures):
                            scorer.score(*f.result(), out.gate)
                if not scorer.enabled:
                    out.checks.append(("warn", "No Gemini key, so the dry run cannot estimate how many results "
                                               "are on the topic."))
                elif scorer.error:
                    out.checks.append(("warn", f"Could not estimate relevance: {scorer.error}."))
        finally:
            scratch.conn.close()


# ---------------------------------------------------------------- background runs for the web app

_runs: dict[str, DryRun] = {}
_lock = threading.Lock()


def start(profile: Profile, plan: SearchPlan, warnings: list[str] | None = None,
          rerun_all: bool = False) -> DryRun:
    """Start a dry run in a background thread (one per profile) and return its live progress.

    The window is worked out here, in the request's thread; the thread only harvests and reports.
    """
    with _lock:
        current = _runs.get(profile.id)
        if current and current.status == "running":
            return current
        s, e, first = run_window(profile, plan=plan)
        progress = DryRun(profile.id, s, e, first, plan_checks(profile, plan, rerun_all),
                          warnings=list(warnings or []))
        _runs[profile.id] = progress
    threading.Thread(target=dry_run, args=(profile, plan), kwargs={"progress": progress}, daemon=True).start()
    return progress


def latest(profile_id: str) -> DryRun | None:
    """This session's dry run for the profile, or the saved result of an earlier one (e.g. after a restart)."""
    if profile_id in _runs:
        return _runs[profile_id]
    saved = saved_results(profile_id)
    if not saved.get("sources"):
        return None
    checks = [SourceCheck(src, **{k: v[k] for k in SAVED_FIELDS if k in v}, reused=True)
              for src, v in saved["sources"].items()]
    out = DryRun(profile_id, datetime.fromisoformat(saved["window_start"]),
                 datetime.fromisoformat(saved["window_end"]), saved.get("first_run", True), checks,
                 status="done")
    out.later = later_steps()
    out.seconds = 0.0
    return out
