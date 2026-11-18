"""Dry run: try a search plan before approving it, without doing anything real.

What runs for real (read-only): the harvest step, so every source is queried with the plan's terms,
qualifiers and feeds over the run's time window, the same way a run does (query expansion, polite
fetching, robots.txt). Plan problems show up here: a source that fails or needs a key, terms that find
nothing, results that are off the topic.

What does not run: parsing, chunking, indexing, clustering, the Claude calls (Thought Generator,
Critic), the digest and the email. The dry run lists them, with what they would need.

Nothing real changes. The harvest runs against a throwaway database in a temporary folder, so the
index, run history, alerts, page cache and the sitemap and leaderboard baselines that decide what is
new next time are untouched. With a Gemini key it also embeds item titles and abstracts (a few cents
at most) to estimate how many look on the topic; that is a rough guide, not the run's relevance gate,
which scores chunks.
"""
from __future__ import annotations

import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from .config import get_config, get_secret, missing_required_keys, smtp_configured, source_available
from .schemas import Item, Profile, Run, SearchPlan
from .storage import Storage, get_storage, use_storage

DONE_STATUSES = ("delivered", "held_for_review", "fallback", "no_new_findings")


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
    gate: float = 0.0

    @property
    def total(self) -> int:
        return sum(s.items for s in self.sources)


def run_window(profile: Profile, storage: Storage | None = None,
               now: datetime | None = None) -> tuple[datetime, datetime, bool]:
    """The window the next real run would use (as Pipeline.window_for): first run, or since the last one."""
    storage = storage or get_storage()
    now = now or datetime.now(timezone.utc)
    done = [r for r in storage.find(Run, profile_id=profile.id) if r.status in DONE_STATUSES and r.mode == "full"]
    if done:
        return max(done, key=lambda r: r.started_at).started_at, now, False
    days = profile.window_days or int(get_config().run["first_run_window_days"])
    return now - timedelta(days=days), now, True


def readiness(profile: Profile) -> list[tuple[str, str]]:
    """What a real run would need, beyond the plan."""
    checks = []
    missing = missing_required_keys()
    checks.append(("bad", f"A real run is blocked until these keys are set: {', '.join(missing)}.") if missing
                  else ("ok", "Required keys are set (Claude and Gemini)."))
    skipped = [s for s in profile.sources if not source_available(s)]
    if skipped:
        checks.append(("warn", f"Skipped for a missing key: {', '.join(skipped)} (set it on the Setup page)."))
    if profile.notify and smtp_configured():
        checks.append(("ok", f"The digest email would go to {profile.notify}."))
    elif profile.notify:
        checks.append(("warn", "No email would be sent: SMTP is not set up. The digest is still on the Digests page."))
    else:
        checks.append(("warn", "No notify address in the profile, so no email. The digest is still on the Digests page."))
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


def _on_topic(items: list[Item], profile: Profile, embedder) -> tuple[dict[str, float], float]:
    from .retrieval.planner import topic_query

    gate = float(get_config().retrieval["relevance_gate"])
    if not items:
        return {}, gate
    texts = [f"{i.title}. {i.summary}"[:2000] for i in items]
    q = embedder.embed_query(topic_query(profile))
    docs = embedder.embed_documents(texts)
    sims = np.asarray(docs) @ np.asarray(q)
    return {i.item_id: float(s) for i, s in zip(items, sims)}, gate


def dry_run(profile: Profile, plan: SearchPlan, clients: dict | None = None, embedder=None,
            progress: DryRun | None = None) -> DryRun:
    """Harvest with the plan in a throwaway database and report per source.

    Never raises: any error, including in setup, ends the dry run as "failed", so a background dry
    run can never stay "running" and block the next one.
    """
    out = progress
    try:
        if out is None:
            start, end, first = run_window(profile)
            out = DryRun(profile.id, start, end, first, [SourceCheck(s) for s in profile.sources])
        _harvest(profile, plan, out, clients, embedder)
        out.status = "done"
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
    from .embeddings import get_embedder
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
                items: list[Item] = []
                for source in profile.sources:  # one source at a time, so the page can show progress
                    check = by_source[source]
                    check.status = "running"
                    t0 = time.monotonic()
                    one = Profile.model_validate({**profile.model_dump(exclude={"fingerprint"}), "sources": [source]})
                    res = IngestResult()
                    got = worker.harvest(one, plan, run, start, end, res)
                    check.seconds = round(time.monotonic() - t0, 1)
                    if source in res.skipped_sources:
                        check.status, check.error = "skipped", "key missing"
                    elif source in res.failed_sources:
                        check.status, check.error = "failed", res.failed_sources[source]
                    else:
                        check.items = len(got)
                        check.expanded = source in res.expanded
                        check.status = "ok" if got else "empty"
                        check.samples = [{"title": i.title, "url": i.url} for i in got[:3]]
                    items.extend(got)
                try:
                    if embedder is not None or get_secret("GEMINI_API_KEY"):
                        sims, out.gate = _on_topic(items, profile, embedder or get_embedder())
                        for check in out.sources:
                            mine = [i for i in items if i.source == check.source]
                            if mine:
                                check.on_topic = sum(1 for i in mine if sims.get(i.item_id, 0) >= out.gate)
                                ranked = sorted(mine, key=lambda i: -sims.get(i.item_id, 0))[:3]
                                check.samples = [{"title": i.title, "url": i.url,
                                                  "similarity": round(sims.get(i.item_id, 0), 2)} for i in ranked]
                    else:
                        out.checks.append(("warn", "No Gemini key, so the dry run cannot estimate how many results "
                                                   "are on the topic."))
                except Exception as exc:  # noqa: BLE001 - the estimate is optional
                    out.checks.append(("warn", f"Could not estimate relevance: {type(exc).__name__}."))
        finally:
            scratch.conn.close()


# ---------------------------------------------------------------- background runs for the web app

_runs: dict[str, DryRun] = {}
_lock = threading.Lock()


def start(profile: Profile, plan: SearchPlan, warnings: list[str] | None = None) -> DryRun:
    """Start a dry run in a background thread (one per profile) and return its live progress.

    The window is worked out here, in the request's thread; the thread only harvests and reports.
    """
    with _lock:
        current = _runs.get(profile.id)
        if current and current.status == "running":
            return current
        s, e, first = run_window(profile)
        progress = DryRun(profile.id, s, e, first, [SourceCheck(x) for x in profile.sources],
                          warnings=list(warnings or []))
        _runs[profile.id] = progress
    threading.Thread(target=dry_run, args=(profile, plan), kwargs={"progress": progress}, daemon=True).start()
    return progress


def latest(profile_id: str) -> DryRun | None:
    return _runs.get(profile_id)
