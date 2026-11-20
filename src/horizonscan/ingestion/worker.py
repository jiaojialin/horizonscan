"""Ingestion worker: the only writer to ChromaDB.

Harvests items from the sources in the confirmed search plan, expands sparse
queries, follows citation hops, links papers to repos and discussions, parses papers
into labelled sections, removes duplicates, holds back suspicious chunks, chunks,
embeds and stores.
"""
from __future__ import annotations

import contextvars
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from datetime import datetime

import numpy as np

from ..config import get_config, source_available
from ..embeddings import Embedder, get_embedder
from ..observability import activity
from ..observability.alerts import alert
from ..observability.trace import timed, trace
from ..checkpoint import HOPS, Checkpoint, seeds_signature
from ..schemas import Chunk, Item, Profile, ReviewCase, Run, SearchPlan
from ..storage import Storage, get_storage
from ..retrieval.store import VectorStore, get_store
from . import holdback, http
from .chunking import chunk_item, embed_text
from .dedup import merge_by_id, near_duplicates
from .discovery import citation_hops, harvest_with_expansion
from .http import PoliteFetcher, SourceError
from .linking import link_items
from .parsing import PaperParser
from .sources import HackerNewsClient, HarvestContext, SemanticScholarClient, SourceClient, make_clients

log = logging.getLogger("horizonscan.worker")


@dataclass
class IngestResult:
    new_item_ids: list[str] = field(default_factory=list)
    chunks_added: int = 0
    chunks_reused: int = 0  # chunks another profile stored, now tagged for this one
    held_back: list[str] = field(default_factory=list)
    duplicates: int = 0
    failed_sources: dict[str, str] = field(default_factory=dict)
    skipped_sources: list[str] = field(default_factory=list)
    item_counts: dict[str, int] = field(default_factory=dict)
    expanded: list[str] = field(default_factory=list)
    abstract_only: list[str] = field(default_factory=list)
    reused_sources: dict[str, str] = field(default_factory=dict)  # source -> run whose saved result was used


class Worker:
    def __init__(self, storage: Storage | None = None, store: VectorStore | None = None,
                 embedder: Embedder | None = None, clients: dict[str, SourceClient] | None = None,
                 use_docling: bool = True, check_source_keys: bool = True):
        self.storage = storage or get_storage()
        self.store = store or get_store()
        self.embedder = embedder or get_embedder()
        self.clients = clients if clients is not None else make_clients()
        self.use_docling = use_docling
        self.check_source_keys = check_source_keys  # off for offline snapshot clients
        self._act: activity.Activity | None = None  # the harvest's live line, also used by process()

    # ------------------------------------------------------------ harvest

    def harvest(self, profile: Profile, plan: SearchPlan, run: Run, window_start: datetime,
                window_end: datetime, result: IngestResult, checkpoint: Checkpoint | None = None) -> list[Item]:
        """Search each source. With a checkpoint, a source saved with the same search is read from it instead,
        and each source that returns is saved there at once."""
        fetcher = PoliteFetcher(self.storage, run.run_id)
        ctx = HarvestContext(profile=profile, plan=plan, window_start=window_start, window_end=window_end,
                             run_id=run.run_id, storage=self.storage, fetcher=fetcher,
                             max_items=int(get_config().ingestion["max_items_per_source"]))
        items: list[Item] = []
        act = self._act = activity.start(run.run_id, "harvest", self.storage)
        names = [s for s in profile.sources if s in self.clients]
        act.items(names)
        found: dict[str, list[Item]] = {}
        pending: list[str] = []
        for source in names:
            saved = checkpoint.items_for(source, plan) if checkpoint else None
            if saved is not None:
                got, expanded, origin = saved
                result.reused_sources[source] = origin
                result.item_counts[source] = len(got)
                act.item(source, activity.REUSED, f"{len(got)} items, saved earlier")
                if expanded:
                    result.expanded.append(source)
                trace(run.run_id, "harvest", "worker", storage=self.storage,
                      detail=f"{source}: {len(got)} items, saved by run {origin} (not searched again)",
                      output_ids=[i.item_id for i in got][:200])
                found[source] = got
                continue
            if self.check_source_keys and not source_available(source):
                result.skipped_sources.append(source)
                act.item(source, activity.SKIPPED, "key missing")
                trace(run.run_id, "harvest", "worker", detail=f"{source}: skipped, key missing")
                continue
            pending.append(source)

        def search(source: str):
            """One source, in a worker thread (or inline). Returns (source, items, expanded, error)."""
            act.item(source, activity.RUNNING)
            act.progress(len(names))
            own = replace(ctx, plan=ctx.plan.model_copy(deep=True))  # query expansion edits the plan it gets
            outer = http.PROGRESS.get()  # a dry run watching this source too

            def show(note: str) -> None:
                act.item(source, activity.RUNNING, note[:120])
                if outer is not None:
                    outer(note)
            token = http.PROGRESS.set(show)
            try:
                with timed(run.run_id, "harvest", "worker", storage=self.storage) as tr:
                    try:
                        got, expanded = harvest_with_expansion(self.clients[source], own)
                    except (SourceError, Exception) as exc:  # noqa: BLE001 - one source never stops the run
                        msg = str(exc)[:300]
                        tr["error"], tr["detail"] = msg, f"{source}: failed"
                        failed = msg
                    else:
                        failed = None
                        tr["detail"] = f"{source}: {len(got)} items{' (expanded)' if expanded else ''}"
                        tr["output_ids"] = [i.item_id for i in got][:200]
            finally:
                http.PROGRESS.reset(token)  # a reused thread never carries this source's notes to the next one
            if failed is not None:
                # Marked here, before this thread takes the next source, so the live list never shows
                # more sources running than there are threads.
                act.item(source, activity.FAILED, failed[:120])
                act.progress(len(names))
                return source, None, False, failed
            act.item(source, activity.DONE, f"{len(got)} items{', terms widened' if expanded else ''}")
            act.progress(len(names))
            return source, got, expanded, None

        def record(outcome) -> None:
            """In the calling thread, as each source finishes: results, alert, checkpoint."""
            source, got, expanded, msg = outcome
            if msg is not None:
                result.failed_sources[source] = msg
                alert(run.run_id, "source_failure", f"{source} failed: {msg}", self.storage)
            else:
                if expanded:
                    result.expanded.append(source)
                result.item_counts[source] = len(got)
                if checkpoint:
                    checkpoint.save_source(source, plan, got, expanded)
                found[source] = got

        # Sources are different sites and APIs, so they are searched in parallel (ingestion.parallel_sources);
        # the polite-fetch delay still holds per site. Each thread carries the caller's context (the storage
        # in use, the dry run's request log).
        workers = max(1, int(get_config().ingestion.get("parallel_sources", 1)))
        if workers == 1 or len(pending) <= 1:
            for source in pending:
                record(search(source))
        else:
            with ThreadPoolExecutor(max_workers=min(workers, len(pending)), thread_name_prefix="harvest") as pool:
                futures = [pool.submit(contextvars.copy_context().run, search, s) for s in pending]
                for f in as_completed(futures):
                    record(f.result())
        for source in names:  # the same order as the profile's sources, however they finished
            items.extend(found.get(source, []))

        papers = [i for i in items if i.source_type == "paper"]
        s2 = self.clients.get("semantic_scholar")
        # Hops need the real Semantic Scholar client; injected offline clients (tests, replay) never reach it.
        if isinstance(s2, SemanticScholarClient) and "semantic_scholar" in profile.sources \
                and len(papers) < int(get_config().ingestion["sparse_threshold"]) * 3:
            # Hops depend only on the seed papers: a saved result counts when the seeds are exactly the same.
            act.line(f"Following citations from {len(papers)} papers (Semantic Scholar)")
            seeds = seeds_signature(papers)
            saved = checkpoint.items_for(HOPS, plan, sig=seeds) if checkpoint else None
            if saved is not None:
                hops, _, origin = saved
                result.reused_sources[HOPS] = origin
                act.item("citation hops", activity.REUSED, f"{len(hops)} items, saved earlier")
            else:
                act.item("citation hops", activity.RUNNING)
                hops = citation_hops(papers, ctx, s2)
                if checkpoint:
                    checkpoint.save_source(HOPS, plan, hops, sig=seeds)
                act.item("citation hops", activity.DONE, f"{len(hops)} items")
            result.item_counts["citation_hops"] = len(hops)
            trace(run.run_id, "citation_hops", "worker", detail=f"{len(hops)} items from citation hops")
            items.extend(hops)
        return items

    # ------------------------------------------------------------ full ingest

    def ingest(self, profile: Profile, plan: SearchPlan, run: Run, window_start: datetime,
               window_end: datetime, checkpoint: Checkpoint | None = None,
               own_runs: set[str] | None = None) -> IngestResult:
        """Harvest and store. own_runs are the failed runs this one resumes: items they stored are kept."""
        result = IngestResult()
        harvested = self.harvest(profile, plan, run, window_start, window_end, result, checkpoint)
        # Items whose held-back chunk the user approved since the last run join this run. With a checkpoint the
        # shared list is only cleared when the run finishes (Pipeline.finish), so a failed run loses none.
        key = f"released:{profile.id}"
        released = list(self.storage.kv_get(key, []) or [])
        if checkpoint:
            if released:
                checkpoint.save_released(released)
            released = checkpoint.released
        result = self.process(harvested, profile, run, result, own_runs=own_runs, act=self._act)
        result.new_item_ids += [i for i in released if i not in result.new_item_ids]
        if not checkpoint and released:
            self.storage.kv_set(key, [])
        return result

    def process(self, harvested: list[Item], profile: Profile, run: Run,
                result: IngestResult | None = None, own_runs: set[str] | None = None,
                act: activity.Activity | None = None) -> IngestResult:
        """Dedup, link, parse, hold back, chunk, embed and store. Used by harvests and follow-ups."""
        result = result or IngestResult()
        act = act or activity.Activity(None, "")  # follow-up searches report nothing
        act.line(f"Removing duplicates among {len(harvested)} items")
        harvested = merge_by_id(harvested)
        own_runs = (own_runs or set()) | {run.run_id}
        counted: dict[str, bool] = {}

        def seen_before(prev_id: str) -> bool:
            """An earlier run of this profile already used the item, unless that run failed (a failed run's
            items were never delivered, so the next run uses them again)."""
            if prev_id in own_runs:
                return False
            if prev_id not in counted:
                prev = self.storage.get(Run, prev_id)
                counted[prev_id] = prev is None or prev.status != "failed"
            return counted[prev_id]

        # Duplicate removal by ID: items this profile has seen before add nothing.
        fresh: list[Item] = []
        reuse_chunks: list[str] = []
        for item in harvested:
            stored = self.storage.get(Item, item.item_id)
            if stored is not None:
                # Used by an earlier run of this profile that did not fail: a duplicate. Stored by this run, a failed run it
                # resumes or any failed run: kept, with the chunks already stored (nothing is embedded again).
                if profile.id in stored.profile_runs and seen_before(stored.profile_runs[profile.id]):
                    result.duplicates += 1
                    continue
                stored.profile_runs[profile.id] = run.run_id
                for link in item.linked_item_ids:
                    if link not in stored.linked_item_ids:
                        stored.linked_item_ids.append(link)
                self.storage.put(stored)
                reuse_chunks += [c.chunk_id for c in self.storage.find(Chunk, item_id=stored.item_id)
                                 if not c.held_back]
                result.new_item_ids.append(stored.item_id)
                continue
            item.profile_runs[profile.id] = run.run_id
            fresh.append(item)
        if reuse_chunks:
            self.store.tag_topic(reuse_chunks, profile.id)
            result.chunks_reused += len(reuse_chunks)

        act.line(f"Linking {len(fresh)} new items across sources")
        self._link(fresh, profile, run)

        fetcher = PoliteFetcher(self.storage, run.run_id)
        parser = PaperParser(fetcher, use_docling=self.use_docling)
        with timed(run.run_id, "parse", "worker", storage=self.storage) as tr:
            for k, item in enumerate(fresh, 1):
                act.line(f"Reading item {k} of {len(fresh)}: {item.title[:70]}")
                parser.parse(item)
                if item.parse_method == "abstract_only":
                    result.abstract_only.append(item.item_id)
            tr["detail"] = (f"{len(fresh)} items; arXiv HTML {sum(i.parse_method == 'arxiv_html' for i in fresh)}, "
                            f"Docling {sum(i.parse_method == 'docling' for i in fresh)}, "
                            f"abstract only {len(result.abstract_only)}")

        chunks: list[Chunk] = []
        for item in fresh:
            if item.citable:
                chunks.extend(chunk_item(item, run.run_id))
        clean, held = [], []
        for c in chunks:
            reason = holdback.check(c.text)
            if reason:
                c.held_back, c.holdback_reason = True, reason
                held.append(c)
            else:
                clean.append(c)

        act.line(f"Embedding {len(clean)} chunks (Gemini) and storing them")
        with timed(run.run_id, "embed_store", "worker", storage=self.storage) as tr:
            vectors = self.embedder.embed_documents([embed_text(c) for c in clean], run.run_id) if clean else None
            kept_chunks: list[Chunk] = []
            if clean:
                _, existing, _ = self.store.vectors_for(self.store.where(profile.id, citable_only=False))
                dup = near_duplicates(vectors, existing if existing.ndim == 2 and existing.shape[0] else None)
                keep_idx = [i for i, d in enumerate(dup) if not d]
                result.duplicates += len(dup) - len(keep_idx)
                kept_chunks = [clean[i] for i in keep_idx]
                citable = {i.item_id: i.citable for i in fresh}
                self.store.add(kept_chunks, vectors[keep_idx], profile.id, citable)
            self.storage.put_many(fresh)
            self.storage.put_many(kept_chunks + held)
            tr["detail"] = f"{len(kept_chunks)} chunks stored, {len(held)} held back, {result.duplicates} duplicates"
            tr["output_ids"] = [c.chunk_id for c in kept_chunks][:200]

        for c in held:
            self.storage.put(ReviewCase(
                run_id=run.run_id, profile_id=profile.id, trigger="held_back_chunk", target_id=c.chunk_id,
                summary=f"Held back: {c.holdback_reason}", context={"text": c.text[:2000], "title": c.title,
                                                                   "url": c.url, "reason": c.holdback_reason},
            ))
            trace(run.run_id, "holdback", "worker", chunk_ids=[c.chunk_id], detail=c.holdback_reason)
        result.held_back = [c.chunk_id for c in held]
        result.chunks_added += len(kept_chunks)
        result.new_item_ids += [i.item_id for i in fresh]
        return result

    def _link(self, items: list[Item], profile: Profile, run: Run) -> None:
        """Cross-source links, plus a Hacker News thread lookup for the top papers and repos."""
        hn = self.clients.get("hackernews")
        if isinstance(hn, HackerNewsClient) and "hackernews" in profile.sources:
            have = {i.item_id for i in items}
            targets = [i for i in items if i.source_type in ("paper", "repo")][:5]
            for t in targets:
                try:
                    hit = hn.thread_for(t.url)
                except (SourceError, Exception):  # noqa: BLE001
                    continue
                if hit and hit.get("objectID") and f"hn:{hit['objectID']}" not in have:
                    thread = hn.hit_item(hit, run.run_id)
                    thread.profile_runs[profile.id] = run.run_id
                    thread.linked_item_ids.append(t.item_id)
                    items.append(thread)
                    have.add(thread.item_id)
        n = link_items(items)
        trace(run.run_id, "link", "worker", detail=f"{n} cross-source links")

    def adopt(self, item_ids: list[str], profile: Profile, run: Run) -> list[str]:
        """Assign stored items to a profile, as if its harvest had returned them (evaluation fault tests)."""
        adopted = []
        chunk_ids = []
        for item in self.storage.find(Item, item_id=item_ids):
            item.profile_runs.setdefault(profile.id, run.run_id)
            self.storage.put(item)
            chunk_ids += [c.chunk_id for c in self.storage.find(Chunk, item_id=item.item_id) if not c.held_back]
            adopted.append(item.item_id)
        self.store.tag_topic(chunk_ids, profile.id)
        return adopted

    # ------------------------------------------------------------ review actions

    def release_chunk(self, chunk_id: str, profile_id: str) -> bool:
        """A user approved a held-back chunk: embed and store it so the next run can use it."""
        chunk = self.storage.get(Chunk, chunk_id)
        if chunk is None:
            return False
        vec = self.embedder.embed_documents([embed_text(chunk)])
        chunk.held_back = False
        self.store.add([chunk], np.asarray(vec), profile_id, {chunk.item_id: True})
        self.storage.put(chunk)
        key = f"released:{profile_id}"
        pending = self.storage.kv_get(key, []) or []
        if chunk.item_id not in pending:
            self.storage.kv_set(key, pending + [chunk.item_id])
        return True
