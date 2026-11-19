"""Retrieval Planner Agent: theme-based filtered MMR retrieval with a relevance gate.

For each of the top themes (by size, then growth) it fetches the fetch_k most similar
chunks inside the theme, ranks them (abstract and results chunks get a section boost;
preference weights from feedback multiply in), and picks k with MMR, at most
max_chunks_per_item from one source item. A theme's top chunk must reach the
relevance gate on the raw cosine similarity. If it does not, a ReAct loop on the
Retrieval Planner LLM rephrases the theme's query (at most max_rephrases times) and may
follow leads with the follow-up tools; then the theme is dropped. If every theme is
dropped, the run is flagged to the user.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..config import get_config
from ..embeddings import Embedder, get_embedder
from ..feedback.preferences import ranking_multiplier, weights
from ..llm import LLM, UNTRUSTED_RULE, BudgetExceeded, LLMError, get_llm, wrap_untrusted
from ..observability import activity
from ..observability.trace import trace
from ..schemas import Item, Profile, Run, Theme
from ..storage import Storage, get_storage
from .followups import TOOLS as FOLLOWUP_TOOLS
from .followups import FollowUps
from .store import VectorStore, get_store

log = logging.getLogger("horizonscan.planner")


@dataclass
class ThemeEvidence:
    theme: Theme
    chunks: list[dict[str, Any]]
    query: str
    top_similarity: float
    passed: bool
    rephrases: int = 0
    queries_tried: list[str] = field(default_factory=list)


@dataclass
class RetrievalResult:
    evidence: list[ThemeEvidence] = field(default_factory=list)
    dropped: list[ThemeEvidence] = field(default_factory=list)
    followups_used: int = 0

    @property
    def all_dropped(self) -> bool:
        return not self.evidence

    @property
    def chunks(self) -> list[dict[str, Any]]:
        return [c for ev in self.evidence for c in ev.chunks]


def mmr(candidates: list[dict[str, Any]], k: int, lam: float, per_item: int) -> list[dict[str, Any]]:
    """Maximal marginal relevance on the ranking score, with a per-item cap."""
    chosen: list[dict[str, Any]] = []
    per: dict[str, int] = {}
    pool = list(candidates)
    while pool and len(chosen) < k:
        best, best_val = None, -1e9
        for c in pool:
            if per.get(c["meta"]["item_id"], 0) >= per_item:
                continue
            redundancy = max((float(np.dot(c["embedding"], s["embedding"])) for s in chosen), default=0.0)
            val = lam * c["rank_score"] - (1 - lam) * redundancy
            if val > best_val:
                best, best_val = c, val
        if best is None:
            break
        chosen.append(best)
        pool.remove(best)
        per[best["meta"]["item_id"]] = per.get(best["meta"]["item_id"], 0) + 1
    return chosen


SYSTEM = """You are the Retrieval Planner of HorizonScan. You are finding evidence for one theme of a
research digest. The first search for the theme did not reach the relevance gate, which means the
retrieved chunks were not similar enough to the query. Rephrase the query with the vocabulary the
items themselves use, or follow a lead with a follow-up tool, then search again. Each search_chunks
call after the first counts as a rephrase. When the gate passes, call finish. If the theme has no
relevant evidence, call give_up. Never guess.
""" + UNTRUSTED_RULE

REACT_TOOLS = [
    {
        "name": "search_chunks",
        "description": "Search the theme's chunks with a new query. Returns the top chunks, their raw cosine "
                       "similarity, and whether the relevance gate passed.",
        "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"],
                         "additionalProperties": False},
    },
    *FOLLOWUP_TOOLS,
    {
        "name": "finish",
        "description": "Stop: the last search passed the relevance gate.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "give_up",
        "description": "Stop: this theme has no evidence that passes the gate.",
        "input_schema": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"],
                         "additionalProperties": False},
    },
]


def topic_query(profile: Profile) -> str:
    return f"{profile.name}. {profile.scope} Key terms: {', '.join(profile.include)}."


class RetrievalPlanner:
    def __init__(self, profile: Profile, run: Run, *, storage: Storage | None = None,
                 store: VectorStore | None = None, embedder: Embedder | None = None, llm: LLM | None = None,
                 worker=None, clients: dict | None = None, window_start_ts: int | None = None,
                 use_react: bool = True):
        cfg = get_config().retrieval
        self.cfg = cfg
        self.profile, self.run = profile, run
        self.storage = storage or get_storage()
        self.store = store or get_store()
        self.embedder = embedder or get_embedder()
        self.llm = llm or get_llm()
        self.worker = worker
        self.window_start_ts = window_start_ts
        self.use_react = use_react
        self._theme_of: dict[str, str] = {}
        self.weights = weights(profile.id, self.storage)
        self.followups = FollowUps(worker, profile, run, clients) if worker is not None else None
        self.llm.budget.set_limit(run.run_id, "planner", int(get_config().run["planner_call_budget"]))

    # ------------------------------------------------------------ one search

    def search(self, theme_item_ids: list[str], query: str | None, vector: np.ndarray | None = None) -> tuple[list[dict], float]:
        """Fetch fetch_k chunks for the theme, rank and pick k with MMR. Returns (chunks, top raw similarity)."""
        if vector is None:
            vector = self.embedder.embed_query(query or "", self.run.run_id)
        # A theme's items are this run's items (plus follow-ups), so the date filter applies only to an
        # unscoped search; it would hide repos pushed in the window and follow-up items.
        where = self.store.where(self.profile.id, since_ts=None if theme_item_ids else self.window_start_ts,
                                 citable_only=True, item_ids=theme_item_ids or None)
        cands = self.store.query(vector, int(self.cfg["fetch_k"]), where)
        if not cands:
            return [], 0.0
        boost = float(self.cfg["section_boost"])
        boosted = set(self.cfg["boosted_sections"])
        for c in cands:
            sec_boost = boost if c["meta"].get("section") in boosted else 1.0
            theme_id = self._theme_of.get(c["meta"]["item_id"])
            c["rank_score"] = c["similarity"] * sec_boost * ranking_multiplier(self.weights, c["meta"].get("feed"), theme_id)
        cands.sort(key=lambda c: -c["rank_score"])
        chosen = mmr(cands, int(self.cfg["k"]), float(self.cfg["mmr_lambda"]), int(self.cfg["max_chunks_per_item"]))
        top = max(c["similarity"] for c in cands)
        return chosen, top

    # ------------------------------------------------------------ all themes

    def retrieve(self, themes: list[Theme]) -> RetrievalResult:
        result = RetrievalResult()
        top = sorted(themes, key=lambda t: (-t.size, -t.growth))[: int(self.cfg["themes_per_digest"])]
        self._theme_of = {iid: t.theme_id for t in themes for iid in t.item_ids}
        gate = float(self.cfg["relevance_gate"])
        items = {i.item_id: i for i in self.storage.find(Item, item_id=[i for t in top for i in t.item_ids])}
        self._act = activity.start(self.run.run_id, "retrieve", self.storage)
        for k, theme in enumerate(top, 1):
            self._theme_line = f"Theme {k} of {len(top)}: {theme.label[:60]}"
            self._act.line(f"{self._theme_line} · searching the index")
            titles = [items[i].title for i in theme.item_ids if i in items][:3]
            # The first query is the user's topic, searched within the theme's items, so the gate measures
            # whether the theme's evidence is relevant to the topic, not how alike the theme's items are.
            query = topic_query(self.profile)
            chunks, sim = self.search(theme.item_ids, query)
            ev = ThemeEvidence(theme=theme, chunks=chunks, query=query, top_similarity=sim, passed=sim >= gate,
                               queries_tried=[query])
            if not ev.passed and self.use_react:
                ev = self.react(theme, ev, titles)
            trace(self.run.run_id, "retrieve", "retrieval_planner", input_ids=[theme.theme_id],
                  chunk_ids=[c["chunk_id"] for c in ev.chunks],
                  scores={"top_similarity": round(ev.top_similarity, 4), "gate": gate, "passed": ev.passed,
                          "rephrases": ev.rephrases},
                  detail=f"theme '{theme.label}': query '{ev.query[:200]}'")
            (result.evidence if ev.passed else result.dropped).append(ev)
        if self.followups:
            result.followups_used = self.followups.used
        return result

    # ------------------------------------------------------------ ReAct loop

    def react(self, theme: Theme, ev: ThemeEvidence, titles: list[str]) -> ThemeEvidence:
        gate = float(self.cfg["relevance_gate"])
        max_rephrases = int(self.cfg["max_rephrases"])
        max_steps = int(self.cfg["react_steps_per_theme"])
        scope_ids = list(theme.item_ids)
        topic_vec = self.embedder.embed_query(topic_query(self.profile), self.run.run_id)
        min_topic_sim = float(self.cfg["min_query_topic_similarity"])
        tools = REACT_TOOLS if self.followups else [t for t in REACT_TOOLS if t["name"] in
                                                    ("search_chunks", "finish", "give_up")]
        first = (
            f"Topic scope: {self.profile.scope}\nTheme label: {theme.label}\n"
            f"Item titles in the theme:\n{wrap_untrusted(chr(10).join('- ' + t for t in titles), 'titles')}\n\n"
            f"First query: {ev.query}\nTop raw similarity: {ev.top_similarity:.3f} (gate {gate}).\n"
            f"Top chunks:\n{self._describe(ev.chunks)}\n\n"
            f"You may rephrase at most {max_rephrases} times."
        )
        messages: list[dict[str, Any]] = [{"role": "user", "content": first}]
        act = getattr(self, "_act", None) or activity.Activity(None, "")
        for _step in range(max_steps):
            act.line(f"{getattr(self, '_theme_line', theme.label)} · below the relevance gate, "
                     f"Retrieval Planner step {_step + 1} (rephrases so far: {ev.rephrases})")
            try:
                res = self.llm.call("retrieval_planner", messages, system=SYSTEM, tools=tools,
                                    run_id=self.run.run_id, stage="planner", step="react",
                                    max_tokens=4000)
            except (BudgetExceeded, LLMError) as exc:
                trace(self.run.run_id, "react", "retrieval_planner", detail="stopped", error=str(exc))
                break
            messages.append({"role": "assistant", "content": res.content})
            if not res.tool_uses:
                break
            results, stop = [], False
            for tu in res.tool_uses:
                name, args = tu["name"], tu.get("input") or {}
                if name == "search_chunks":
                    if ev.rephrases >= max_rephrases:
                        out = "Rephrase limit reached. Call finish or give_up."
                    else:
                        ev.rephrases += 1
                        q = str(args.get("query", ""))[:500]
                        qvec = self.embedder.embed_query(q, self.run.run_id)
                        drift = float(np.dot(qvec, topic_vec))
                        if drift < min_topic_sim:
                            ev.queries_tried.append(q)
                            results.append({"type": "tool_result", "tool_use_id": tu["id"], "content":
                                            f"Rejected: this query drifts from the user's topic (similarity "
                                            f"{drift:.2f} < {min_topic_sim}). Rephrase closer to the topic "
                                            f"({ev.rephrases}/{max_rephrases} rephrases used)."})
                            continue
                        chunks, sim = self.search(scope_ids, q, vector=qvec)
                        ev.queries_tried.append(q)
                        if sim > ev.top_similarity or sim >= gate:
                            ev.chunks, ev.top_similarity, ev.query = chunks, sim, q
                        ev.passed = ev.top_similarity >= gate
                        out = (f"Top raw similarity {sim:.3f}; gate {'PASSED' if sim >= gate else 'not passed'} "
                               f"({ev.rephrases}/{max_rephrases} rephrases used).\n{self._describe(chunks)}")
                elif name in ("finish", "give_up"):
                    out, stop = "OK", True
                elif self.followups:
                    out = self.followups.call(name, args)
                    for iid in self.followups.added_item_ids:
                        if iid not in scope_ids:
                            scope_ids.append(iid)
                else:
                    out = f"Unknown tool {name}."
                results.append({"type": "tool_result", "tool_use_id": tu["id"], "content": out})
            messages.append({"role": "user", "content": results})
            if stop or ev.passed:
                break
        return ev

    @staticmethod
    def _describe(chunks: list[dict[str, Any]]) -> str:
        rows = []
        for c in chunks:
            snippet = " ".join(c["text"].split())[:300]
            rows.append(json.dumps({"chunk_id": c["chunk_id"], "title": c["meta"].get("title", "")[:120],
                                    "section": c["meta"].get("section"), "similarity": round(c["similarity"], 3)})
                        + "\n" + wrap_untrusted(snippet, "chunk"))
        return "\n".join(rows) or "(no chunks)"
