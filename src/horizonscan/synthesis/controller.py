"""ToT beam search controller: budgets, backtrack and tie rule.

Depth 1: the Thought Generator proposes 3 outlines. Depth 2: 2 evidence mappings per
surviving outline. Depth 3: 1 final draft per surviving mapping. After each depth the
Critic scores each branch; a branch below the threshold, or with a contradicted claim,
is pruned, and the beam keeps the top 2. Branches within the tie margin are ordered by
citation density. When a depth leaves no branch, the controller backtracks once to the
best pruned outline or mapping. At the call budget it returns the best draft that passed so far,
or nothing (the run then sends the fallback summary).

Design note (changed during implementation): the plan had the CrewAI agents call the
branch-state MCP tools themselves. Tool calls cost an LLM round trip each and would
break the 20-call budget (9 nodes x score + generate already uses up to 14 calls), so
the controller calls the MCP tools on the agents' behalf. Both agents still read and
write one shared tree in the MCP server.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..config import get_config
from ..llm import LLM, BudgetExceeded, LLMError, get_llm
from ..observability.alerts import alert
from ..observability import activity
from ..observability.trace import trace
from ..schemas import Branch, Run
from ..storage import Storage, get_storage
from .critic import Critic, CriticScore, citation_density, weighted_total
from .generator import ThoughtGenerator

log = logging.getLogger("horizonscan.controller")


@dataclass
class SynthesisResult:
    best: Branch | None = None
    nodes: list[Branch] = field(default_factory=list)
    budget_hit: bool = False
    backtracked: bool = False
    calls: int = 0
    failure: str | None = None

    @property
    def passed(self) -> bool:
        return self.best is not None and self.best.depth == get_config().tot["depth"]


class BeamController:
    def __init__(self, run: Run, evidence: str, known_chunk_ids: set[str], *, branches, llm: LLM | None = None,
                 storage: Storage | None = None):
        cfg = get_config().tot
        self.cfg = cfg
        self.run = run
        self.llm = llm or get_llm()
        self.storage = storage or get_storage()
        self.branches = branches  # BranchClient (MCP) or LocalBranches
        self.known = known_chunk_ids
        self.gen = ThoughtGenerator(self.llm, run.run_id, evidence)
        self.critic = Critic(self.llm, run.run_id, evidence)
        self.threshold = float(cfg["critic_threshold"])
        self.tie = float(cfg["tie_margin"])
        self.beam_width = int(cfg["beam_width"])
        self.branching = [int(x) for x in cfg["branching"]]
        self.llm.budget.set_limit(run.run_id, "synthesis", int(cfg["llm_call_budget"]))
        self.result = SynthesisResult()
        self.act = activity.start(run.run_id, "synthesize", self.storage)
        self.backtracks_left = int(cfg["max_backtracks"])

    # ------------------------------------------------------------ helpers

    def _sort_key(self, nodes: list[Branch]) -> list[Branch]:
        """Best first. Scores within the tie margin are ordered by citation density."""
        ordered = sorted(nodes, key=lambda n: -(n.total_score or 0))
        out: list[Branch] = []
        for n in ordered:
            out.append(n)
            i = len(out) - 1
            while i > 0 and abs((out[i - 1].total_score or 0) - (n.total_score or 0)) <= self.tie \
                    and out[i - 1].citation_density < n.citation_density:
                out[i - 1], out[i] = out[i], out[i - 1]
                i -= 1
        return out

    def _add(self, depth: int, content: dict[str, Any], parent: Branch | None) -> Branch:
        node_id = self.branches.create_node(self.run.run_id, depth, content, parent.node_id if parent else None)["node_id"]
        node = self.storage.get(Branch, node_id)
        self.result.nodes.append(node)
        return node

    LEVELS = {1: "outline", 2: "mapping", 3: "draft"}

    def _score(self, node: Branch, k: int = 1, n: int = 1) -> Branch:
        self.act.line(f"Depth {node.depth}: Critic scoring {self.LEVELS.get(node.depth, 'branch')} {k} of {n}")
        score: CriticScore = self.critic.score(node.content, node.depth)
        total = weighted_total(score)
        density = citation_density(node.content, self.known)
        scores = {"factuality": score.factuality, "completeness": score.completeness,
                  "logical_flow": score.logical_flow}
        self.branches.record_score(node.node_id, scores, total, density)
        contradicted = [v for v in score.verdicts if v.verdict == "contradicted"]
        invalid = [c for cl in _claims(node.content) for c in cl if c not in self.known]
        node = self.storage.get(Branch, node.node_id)
        node.content.setdefault("_critic", {"verdicts": [v.model_dump() for v in score.verdicts],
                                            "comment": score.comment})
        self.storage.put(node)
        reason = None
        if contradicted:
            reason = f"contradicts its chunk: {contradicted[0].claim[:120]}"
        elif total < self.threshold:
            reason = f"score {total:.2f} below threshold {self.threshold}"
        elif invalid and node.depth == len(self.branching):
            reason = f"cites unknown chunk IDs: {invalid[:3]}"
        if reason:
            self.branches.prune_node(node.node_id, reason)
        trace(self.run.run_id, f"tot_score_d{node.depth}", "critic", input_ids=[node.node_id],
              scores={**scores, "total": total, "citation_density": density, "pruned": bool(reason)},
              detail=reason or "kept")
        return self.storage.get(Branch, node.node_id)

    def _beam(self, depth: int, candidate_ids: set[str]) -> list[Branch]:
        """The top beam_width among the children created in this pass (read back through the MCP server).

        Restricting to this pass's children keeps nodes from an earlier pass (left active before a
        backtrack) from crowding out the backtracked branch's children.
        """
        active = [Branch.model_validate(n) for n in self.branches.get_active_beam(self.run.run_id, depth)]
        active = [n for n in active if n.node_id in candidate_ids]
        ranked = self._sort_key(active)
        for extra in ranked[self.beam_width:]:
            self.branches.prune_node(extra.node_id, "outside the beam")
        return ranked[: self.beam_width]

    def _backtrack(self) -> list[Branch]:
        """Revive the best pruned outline or mapping. A draft that failed the final gate is never revived,
        and neither is a branch that contradicts a chunk."""
        if self.backtracks_left <= 0:
            return []
        depth_max = len(self.branching)
        candidates = [n for n in self.branches.all_nodes(self.run.run_id)
                      if n.status == "pruned" and n.depth < depth_max and n.total_score is not None
                      and not (n.prune_reason or "").startswith("contradicts")]
        if not candidates:
            return []
        best = self._sort_key(candidates)[0]
        self.backtracks_left -= 1
        self.act.line(f"Backtracking: every branch at the next depth was pruned; retrying from the best "
                      f"pruned {self.LEVELS.get(best.depth, 'branch')} ({best.total_score:.2f})")
        self.result.backtracked = True
        self.branches.revive(best.node_id)
        trace(self.run.run_id, "tot_backtrack", "controller", input_ids=[best.node_id],
              scores={"total": best.total_score or 0}, detail=f"revived depth-{best.depth} branch")
        return [self.storage.get(Branch, best.node_id)]

    def _best_draft(self) -> Branch | None:
        """The best final draft that passed the Critic (never a pruned one)."""
        depth_max = len(self.branching)
        drafts = [n for n in self.branches.all_nodes(self.run.run_id)
                  if n.depth == depth_max and n.total_score is not None and n.status in ("active", "selected")]
        return self._sort_key(drafts)[0] if drafts else None

    # ------------------------------------------------------------ the search

    def expand(self, parent: Branch | None, depth: int) -> list[Branch]:
        n = self.branching[depth - 1]
        what = {1: f"{n} outline{'s' if n > 1 else ''}", 2: f"{n} evidence mapping{'s' if n > 1 else ''}",
                3: "the draft"}.get(depth, "branches")
        self.act.line(f"Depth {depth}: Thought Generator writing {what}")
        if depth == 1:
            outs = self.gen.outlines(n).outlines[:n]
            contents = [o.model_dump() for o in outs]
        elif depth == 2:
            outs = self.gen.mappings(_clean(parent.content), n).outlines[:n]
            contents = [o.model_dump() for o in outs]
        else:
            contents = [self.gen.draft(_clean(parent.content)).model_dump()]
        children = [self._add(depth, c, parent) for c in contents]
        return [self._score(c, k, len(children)) for k, c in enumerate(children, 1)]

    def search(self) -> SynthesisResult:
        depth_max = len(self.branching)
        frontier: list[Branch | None] = [None]
        depth = 1
        try:
            while depth <= depth_max:
                created: set[str] = set()
                for parent in frontier:
                    created |= {c.node_id for c in self.expand(parent, depth)}
                beam = self._beam(depth, created)
                if beam and depth == depth_max:
                    break
                if beam:
                    frontier, depth = beam, depth + 1
                    continue
                revived = self._backtrack()
                if not revived:
                    break
                frontier, depth = revived, revived[0].depth + 1
        except BudgetExceeded as exc:
            self.result.budget_hit = True
            alert(self.run.run_id, "budget_hit", f"synthesis stopped at the call budget: {exc}", self.storage)
        except LLMError as exc:
            self.result.failure = str(exc)
            alert(self.run.run_id, "schema_failure", f"synthesis: {exc}", self.storage)
        # At the budget too, only a draft that passed the Critic is returned; otherwise the run falls back.
        best = self._best_draft()
        if best is not None:
            self.branches.select(best.node_id)
            self.result.best = self.storage.get(Branch, best.node_id)
        self.result.calls = self.llm.budget.used(self.run.run_id, "synthesis")
        self.result.nodes = self.branches.all_nodes(self.run.run_id)
        trace(self.run.run_id, "tot_done", "controller",
              output_ids=[self.result.best.node_id] if self.result.best else [],
              scores={"calls": self.result.calls, "nodes": len(self.result.nodes),
                      "budget_hit": self.result.budget_hit, "backtracked": self.result.backtracked,
                      "best": self.result.best.total_score if self.result.best else None})
        return self.result


def _clean(content: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in content.items() if not k.startswith("_")}


def _claims(content: dict[str, Any]) -> list[list[str]]:
    from .critic import claims_of

    return [c["chunk_ids"] for c in claims_of(content)]
