"""The orchestrator: one run for one profile, as a LangChain (LCEL) chain of stages.

check -> learn -> harvest+index -> cluster -> retrieve -> synthesize -> check output
-> route -> render+notify. Deterministic code routes state between the stages and
enforces the budgets; the beam search loop is plain Python inside the synthesize
stage. Each stage writes the run's current stage to SQLite for the live Runs page.

Each run saves every source's harvest as it arrives (checkpoint.py). Resuming a failed run starts a new
run over the same window that reads the sources saved with the same search from that checkpoint and only
searches the rest again; items the failed run already stored are reused without re-embedding.

Modes (evaluation configurations):
  full         C. Full HorizonScan: filtered MMR + gate, ToT beam search with the Critic, checks and triggers
  rag_single   B. RAG, single pass: same retrieval, one LLM call over the same chunks, no checks
  prompt_only  A. Prompt-only baseline: no retrieval, one LLM call, no checks
"""
from __future__ import annotations

import logging
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from langchain_core.runnables import RunnableLambda

from . import checkpoint as checkpoints
from . import versions
from .analysis.clustering import cluster
from .config import redact
from .embeddings import Embedder, EmbeddingQuotaError, get_embedder
from .feedback.preferences import apply_pending
from .guardrails import fallback as fallback_mod
from .guardrails.input_checks import InputCheckError, check_keys, check_plan, check_profile
from .guardrails.output_checks import CheckReport, check_draft
from .ingestion.worker import IngestResult, Worker
from .llm import LLM, BudgetExceeded, get_llm
from .observability.alerts import alert
from .observability.report import write_report
from .observability.trace import trace
from .profiles import load_profile
from .retrieval.planner import RetrievalPlanner, RetrievalResult
from .retrieval.search_plan import approved_plan
from .retrieval.store import VectorStore, get_store
from .review import triggers
from .schemas import Item, Profile, ReviewCase, Run, SearchPlan, Theme
from .storage import Storage, get_storage

log = logging.getLogger("horizonscan.pipeline")


class StopRun(Exception):
    """A stage decided the run ends here with a given status."""

    def __init__(self, status: str, note: str = ""):
        super().__init__(note)
        self.status = status
        self.note = note


@dataclass
class RunState:
    profile: Profile
    run: Run
    plan: SearchPlan | None = None
    ingest: IngestResult | None = None
    item_ids: list[str] = field(default_factory=list)
    themes: list[Theme] = field(default_factory=list)
    retrieval: RetrievalResult | None = None
    chunks: dict[str, dict[str, Any]] = field(default_factory=dict)
    synthesis: Any = None
    draft: dict[str, Any] | None = None
    checked: dict[str, Any] | None = None
    report: CheckReport | None = None
    routing: Any = None
    weight_changes: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    status: str = "running"
    fallback: list[dict] | None = None
    digest: Any = None
    checkpoint: checkpoints.Checkpoint | None = None
    own_runs: set[str] = field(default_factory=set)  # this run and the failed runs it resumes


class Pipeline:
    def __init__(self, *, storage: Storage | None = None, store: VectorStore | None = None,
                 embedder: Embedder | None = None, llm: LLM | None = None, worker: Worker | None = None,
                 branches_factory=None, notify: bool = True, ingest: bool = True,
                 snapshot_item_ids: list[str] | None = None, window: tuple[datetime, datetime] | None = None,
                 require_keys: bool = True, use_docling: bool = True):
        self.storage = storage or get_storage()
        self.store = store or get_store()
        self.embedder = embedder or get_embedder()
        self.llm = llm or get_llm()
        self.worker = worker or Worker(self.storage, self.store, self.embedder, use_docling=use_docling)
        self.branches_factory = branches_factory
        self.notify = notify
        self.do_ingest = ingest
        self.snapshot_item_ids = snapshot_item_ids
        self.window = window
        self.require_keys = require_keys

    # ------------------------------------------------------------ helpers

    def _stage(self, st: RunState, name: str) -> None:
        st.run.stage = name
        st.run.llm_calls = self.llm.budget.used(st.run.run_id)
        st.run.tokens = self.llm.budget.tokens.get(st.run.run_id, 0)
        self.storage.put(st.run)
        trace(st.run.run_id, "stage", "orchestrator", detail=name, storage=self.storage)

    def window_for(self, profile: Profile, now: datetime,
                   plan: SearchPlan | None = None) -> tuple[datetime, datetime]:
        """The first run of a plan version looks back first_run_window_days; later runs of that version start where
        the previous successful one ended (versions.window). `plan` defaults to the approved plan."""
        if self.window:
            return self.window
        plan = plan if plan is not None else approved_plan(profile, self.storage)
        start, end, _, _ = versions.window(profile, plan, self.storage, now)
        return start, end

    # ------------------------------------------------------------ stages

    def s_check(self, st: RunState) -> RunState:
        self._stage(st, "check")
        check_profile(st.profile)
        if self.require_keys:
            check_keys()
        st.plan = check_plan(st.profile, self.storage)
        return st

    def s_learn(self, st: RunState) -> RunState:
        self._stage(st, "learn")
        st.weight_changes = apply_pending(st.profile.id, st.run.run_id, self.storage)
        return st

    def s_ingest(self, st: RunState) -> RunState:
        self._stage(st, "harvest")
        if not self.do_ingest:
            st.item_ids = list(self.snapshot_item_ids or [])
            return st
        res = self.worker.ingest(st.profile, st.plan, st.run, st.run.window_start, st.run.window_end,
                                 checkpoint=st.checkpoint, own_runs=st.own_runs)
        st.ingest = res
        st.item_ids = res.new_item_ids
        st.run.item_counts = res.item_counts
        st.run.reused_sources = sorted(res.reused_sources)
        if st.run.resumed_from:
            searched = [s for s in res.item_counts if s not in res.reused_sources]
            st.notes.append(f"Resumed failed run {st.run.resumed_from}: {len(res.reused_sources)} source result(s) "
                            f"reused from its saved harvest" + (f", searched again: {', '.join(searched)}."
                                                                if searched else "."))
        st.run.failed_sources = sorted(set(res.failed_sources) | set(res.skipped_sources))
        if res.skipped_sources:
            st.notes.append(f"Skipped (key missing): {', '.join(res.skipped_sources)}.")
        if res.abstract_only:
            st.notes.append(f"{len(res.abstract_only)} paper(s) were read from the abstract only.")
        if res.held_back:
            st.notes.append(f"{len(res.held_back)} chunk(s) were held back for review.")
        self.storage.put(st.run)
        return st

    def s_cluster(self, st: RunState) -> RunState:
        self._stage(st, "cluster")
        if st.run.mode == "prompt_only":
            return st
        st.themes = cluster(st.run, st.item_ids, storage=self.storage, store=self.store, llm=self.llm)
        if not st.themes:
            raise StopRun("no_new_findings", "no new items to cluster")
        return st

    def s_retrieve(self, st: RunState) -> RunState:
        self._stage(st, "retrieve")
        if st.run.mode == "prompt_only":
            return st
        planner = RetrievalPlanner(st.profile, st.run, storage=self.storage, store=self.store,
                                   embedder=self.embedder, llm=self.llm,
                                   worker=self.worker if self.do_ingest else None,
                                   window_start_ts=int(st.run.window_start.timestamp()) if st.run.window_start else None)
        st.retrieval = planner.retrieve(st.themes)
        if st.retrieval.all_dropped:
            self.storage.put(ReviewCase(
                run_id=st.run.run_id, profile_id=st.profile.id, trigger="relevance_gate_failed",
                target_id=st.run.run_id, summary="Every theme failed the relevance gate after the rephrases.",
                context={"themes": [{"label": ev.theme.label, "top_similarity": round(ev.top_similarity, 3),
                                     "queries": ev.queries_tried} for ev in st.retrieval.dropped]}))
            alert(st.run.run_id, "gate_failed", "every theme failed the relevance gate; the run is flagged", self.storage)
            raise StopRun("held_for_review", "relevance gate failed for every theme")
        items = {i.item_id: i for i in self.storage.find(
            Item, item_id=list({c["meta"]["item_id"] for c in st.retrieval.chunks}))}
        for c in st.retrieval.chunks:
            it = items.get(c["meta"]["item_id"])
            st.chunks[c["chunk_id"]] = {**c, "publisher": (it.authors[0] if it and it.authors else "")}
        return st

    def s_synthesize(self, st: RunState) -> RunState:
        self._stage(st, "synthesize")
        from .synthesis import baselines

        if st.run.mode == "prompt_only":
            st.draft = baselines.prompt_only(st.profile, st.run, self.llm)
            return st
        evidence_themes = [{"theme_id": ev.theme.theme_id, "label": ev.theme.label, "size": ev.theme.size,
                            "growth": ev.theme.growth, "is_new": ev.theme.is_new,
                            "chunk_ids": [c["chunk_id"] for c in ev.chunks]} for ev in st.retrieval.evidence]
        from .synthesis.generator import evidence_payload

        evidence = evidence_payload(evidence_themes, st.chunks)
        if st.run.mode == "rag_single":
            st.draft = baselines.rag_single(evidence, st.run, self.llm)
            return st
        from .synthesis.controller import BeamController
        from .synthesis.mcp_server import BranchClient

        branches = (self.branches_factory or BranchClient)(self.storage)
        try:
            ctl = BeamController(st.run, evidence, set(st.chunks), branches=branches, llm=self.llm, storage=self.storage)
            st.synthesis = ctl.search()
        finally:
            branches.close()
        if st.synthesis.best is None:
            raise StopRun("fallback", st.synthesis.failure or "no Tree-of-Thought branch passed the final gate")
        st.draft = {k: v for k, v in st.synthesis.best.content.items() if not k.startswith("_")}
        if st.draft.get("no_supported_finding"):
            raise StopRun("no_new_findings", "the Thought Generator found no supported finding")
        return st

    def s_check_output(self, st: RunState) -> RunState:
        self._stage(st, "check_output")
        if st.run.mode != "full":
            # Baselines run without checks: claims go out as written, for comparison.
            st.checked = baselines_unchecked(st.draft)
            return st
        from .observability import activity

        n = len(st.draft.get("executive_summary", [])) + len(st.draft.get("bullets", []))
        activity.start(st.run.run_id, "check_output", self.storage,
                       f"Checking {n} claims against their cited chunks")
        st.checked, st.report = check_draft(st.draft, st.chunks)
        trace(st.run.run_id, "output_check", "output_checker",
              scores={"claims": len(st.report.claims), "dropped": len(st.report.dropped),
                      "reworded": len(st.report.reworded), "flagged": len(st.report.flagged_new_best),
                      "invalid_citations": st.report.invalid_citations},
              detail="; ".join(f"dropped '{c.text[:60]}': {c.check_note}" for c in st.report.dropped)[:2000])
        if not st.checked["executive_summary"] and not st.checked["bullets"]:
            raise StopRun("fallback", "every claim failed the output check")
        return st

    def s_route(self, st: RunState) -> RunState:
        self._stage(st, "route")
        st.status = "delivered"
        if st.run.mode == "full":
            st.routing = triggers.evaluate(st.run, st.synthesis.best if st.synthesis else None, st.report)
            for case in st.routing.cases:
                self.storage.put(case)
            if st.routing.hold_digest:
                st.status = "held_for_review"
        return st

    # ------------------------------------------------------------ run

    def chain(self):
        return (RunnableLambda(self.s_check) | RunnableLambda(self.s_learn) | RunnableLambda(self.s_ingest)
                | RunnableLambda(self.s_cluster) | RunnableLambda(self.s_retrieve) | RunnableLambda(self.s_synthesize)
                | RunnableLambda(self.s_check_output) | RunnableLambda(self.s_route))

    def run(self, profile: Profile | str, mode: str = "full", run_id: str | None = None,
            resume_from: str | None = None) -> Run:
        """Run a profile. With resume_from (a failed run of the same profile), reuse that run's saved harvest."""
        from .storage import use_storage

        with use_storage(self.storage):
            return self._run(profile, mode, run_id, resume_from)

    def _run(self, profile: Profile | str, mode: str, run_id: str | None, resume_from: str | None = None) -> Run:
        profile = load_profile(profile) if isinstance(profile, str) else profile
        now = datetime.now(timezone.utc)
        old = self.storage.get(Run, resume_from) if resume_from else None
        if resume_from:
            if old is None or old.profile_id != profile.id:
                raise ValueError(f"run {resume_from} is not a run of {profile.id}, so it cannot be resumed")
            later = checkpoints.resumed_by(resume_from, self.storage)
            # The queued run runner.resume_run made for this worker is allowed; any other resume is not.
            if later is not None and later.run_id != run_id:
                raise ValueError(f"run {resume_from} was already resumed by run {later.run_id}")
            if old.status != "failed":
                raise ValueError(f"run {resume_from} {old.status.replace('_', ' ')}; only a failed run can be resumed")
            if checkpoints.superseded(old, self.storage):
                raise ValueError(f"a newer run of {profile.id} has finished since run {resume_from} failed")
        run = self.storage.get(Run, run_id) if run_id else None
        run = run or Run(profile_id=profile.id, mode=mode, **({"run_id": run_id} if run_id else {}))
        run.status, run.started_at, run.mode = "running", now, (old.mode if old else mode)
        if old:
            run.resumed_from = old.run_id
            run.window_start, run.window_end = old.window_start, old.window_end
            run.plan_id, run.profile_version = old.plan_id, old.profile_version
        else:
            plan = approved_plan(profile, self.storage)  # None: the check stage stops the run
            if plan is not None:
                run.plan_id, run.profile_version = plan.plan_id, versions.register(plan, self.storage)
            run.window_start, run.window_end = self.window_for(profile, now, plan)
        self.storage.put(run)
        st = RunState(profile=profile, run=run)
        st.checkpoint = (checkpoints.start_from(old.run_id, run.run_id, self.storage) if old
                         else checkpoints.Checkpoint(run.run_id, self.storage))
        st.own_runs = set(checkpoints.lineage(run, self.storage))
        try:
            st = self.chain().invoke(st)
        except StopRun as stop:
            st.status = stop.status
            if stop.note:
                st.notes.append(stop.note)
            if stop.status == "fallback":
                alert(run.run_id, "fallback", stop.note or "fallback summary sent", self.storage)
        except BudgetExceeded as exc:
            st.status = "fallback"
            st.notes.append(str(exc))
            alert(run.run_id, "budget_hit", str(exc), self.storage)
        except InputCheckError as exc:
            st.status = "failed"
            run.error = str(exc)
            alert(run.run_id, exc.kind, str(exc), self.storage)
        except EmbeddingQuotaError as exc:  # a used-up Gemini quota: say so plainly, no traceback
            st.status = "failed"
            run.error = redact(str(exc))[:1000]
            alert(run.run_id, "run_failed", f"stage {run.stage}: {run.error}", self.storage)
        except Exception as exc:  # noqa: BLE001 - a failed run is reported, not raised
            st.status = "failed"
            run.error = redact(f"{type(exc).__name__}: {exc}")[:1000]
            log.error("run %s failed: %s", run.run_id, redact(traceback.format_exc()))
            alert(run.run_id, "run_failed", f"stage {run.stage}: {run.error}", self.storage)
        return self.finish(st)

    def finish(self, st: RunState) -> Run:
        from .digest.render import build_digest

        run = st.run
        run.status = st.status
        run.ended_at = datetime.now(timezone.utc)
        run.llm_calls = self.llm.budget.used(run.run_id)
        run.tokens = self.llm.budget.tokens.get(run.run_id, 0)
        if st.status == "fallback":
            st.fallback = fallback_mod.fallback_items(st.item_ids, self.storage, st.themes)
        dropped = [ev.theme.label for ev in (st.retrieval.dropped if st.retrieval else [])]
        selected = [ev.theme for ev in st.retrieval.evidence] if st.retrieval else []
        try:
            if st.status != "failed" or run.stage not in ("check",):
                st.digest = build_digest(
                    run=run, profile=st.profile, status=st.status if st.status != "running" else "failed",
                    themes=selected or st.themes[:3], checked=st.checked if st.status in ("delivered", "held_for_review") else None,
                    chunks=st.chunks, dropped_themes=dropped, failed_sources=run.failed_sources, notes=st.notes,
                    storage=self.storage, fallback=st.fallback,
                    report_claims=st.report.claims if st.report else None)
        except Exception as exc:  # noqa: BLE001
            log.error("digest render failed: %s", exc)
            alert(run.run_id, "run_failed", f"digest render failed: {exc}", self.storage)
        run.stage = "done"
        self.storage.put(run)
        from .observability import activity

        if run.status != "failed":  # a failed run keeps its last line: it shows where the run stopped
            activity.clear(run.run_id, self.storage)
        if run.status != "failed":
            if st.checkpoint and st.checkpoint.released:  # approved chunks this run used are now done
                key = f"released:{st.profile.id}"
                left = [i for i in (self.storage.kv_get(key, []) or []) if i not in set(st.checkpoint.released)]
                self.storage.kv_set(key, left)
            checkpoints.discard(run, self.storage)  # only a failed run can be resumed
        try:
            from .digest.render import digest_dir

            path = st.digest.report_path if st.digest else digest_dir(st.profile.id, run) / "report.html"
            write_report(run, self.storage, st.profile.name, path, st.weight_changes)
        except Exception as exc:  # noqa: BLE001
            log.error("report failed: %s", exc)
        if self.notify:
            from .notify.email import send_for_run

            send_for_run(run.run_id, self.storage)
        return run


def baselines_unchecked(draft: dict[str, Any]) -> dict[str, Any]:
    from .schemas import Claim

    out = dict(draft)
    out["executive_summary"] = [Claim(text=c["text"], chunk_ids=c.get("chunk_ids", []), check_result="passed")
                                for c in draft.get("executive_summary", [])]
    out["bullets"] = [Claim(text=b["text"], chunk_ids=b.get("chunk_ids", []), theme_id=b.get("theme_id"),
                            check_result="passed") for b in draft.get("bullets", [])]
    return out


def run_profile(profile_id: str, mode: str = "full", run_id: str | None = None,
                resume_from: str | None = None, **kw) -> Run:
    return Pipeline(**kw).run(profile_id, mode=mode, run_id=run_id, resume_from=resume_from)
