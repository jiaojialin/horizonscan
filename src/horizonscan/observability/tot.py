"""The Tree-of-Thought search of one run, as a tree: for the Runs page (live) and the run report.

Synthesis is a beam search (synthesis/controller.py): the Thought Generator proposes outlines (depth 1),
evidence mappings per surviving outline (depth 2) and one draft per surviving mapping (depth 3); the
Critic scores every node, nodes below the threshold or outside the beam are pruned, the controller may
backtrack once to the best pruned outline or mapping, and the best passing draft is selected. Every node
is a Branch record, saved when it is created and updated when it is scored, pruned or selected, so the
tree can be drawn while the search is still running.
"""
from __future__ import annotations

import html as _html
from dataclasses import dataclass, field
from typing import Any

from ..config import get_config
from ..schemas import Branch, Run, TraceRecord
from ..storage import Storage, get_storage

LEVEL = {1: "Outline", 2: "Mapping", 3: "Draft"}
STATUS_TEXT = {"selected": "selected", "kept": "kept", "passed": "passed, not chosen", "pruned": "pruned",
               "scoring": "being scored"}


@dataclass
class TotNode:
    node_id: str
    depth: int
    level: str
    label: str
    scores: dict[str, float]
    total: float | None
    status: str  # selected, kept (still in the beam), passed (finished run, not chosen), pruned, scoring
    reason: str = ""
    revived: bool = False
    on_path: bool = False  # on the path from an outline to the selected draft
    children: list["TotNode"] = field(default_factory=list)


@dataclass
class TotTree:
    roots: list[TotNode]
    threshold: float
    beam: int
    count: dict[int, int]
    pruned: int
    backtracked: bool
    winner: TotNode | None

    @property
    def empty(self) -> bool:
        return not self.roots

    def summary(self) -> str:
        parts = [f"{self.count.get(d, 0)} {LEVEL[d].lower()}{'s' if self.count.get(d, 0) != 1 else ''}"
                 for d in (1, 2, 3) if self.count.get(d)]
        text = " → ".join(parts)
        if self.pruned:
            text += f" · {self.pruned} pruned"
        if self.backtracked:
            text += " · backtracked once"
        if self.winner is not None and self.winner.total is not None:
            text += f" · selected draft scored {self.winner.total:.2f}"
        return text


def _label(content: dict[str, Any], depth: int) -> str:
    text = ""
    if depth < 3:
        text = content.get("angle") or ""
        if not text and content.get("sections"):
            text = "; ".join(s.get("heading", "") for s in content["sections"][:3])
    else:
        summary = content.get("executive_summary") or []
        if summary:
            text = summary[0].get("text", "") if isinstance(summary[0], dict) else str(summary[0])
        elif content.get("bullets"):
            text = content["bullets"][0].get("text", "")
    text = " ".join(str(text).split())
    return text if len(text) <= 160 else text[:157] + "…"


def tot_tree(run_id: str, storage: Storage | None = None) -> TotTree:
    st = storage or get_storage()
    cfg = get_config().tot
    threshold = float(cfg["critic_threshold"])
    branches = sorted(st.find(Branch, run_id=run_id), key=lambda b: (b.depth, b.created_at))
    revived = {i for t in st.find(TraceRecord, run_id=run_id) if t.step == "tot_backtrack" for i in t.input_ids}
    run = st.get(Run, run_id)
    finished = run is not None and run.status not in ("queued", "running")
    nodes: dict[str, TotNode] = {}
    for b in branches:
        if b.status == "selected":
            status = "selected"
        elif b.status == "pruned":
            status = "pruned"
        elif b.total_score is None:
            status = "scoring"
        else:
            status = "passed" if finished else "kept"
        nodes[b.node_id] = TotNode(b.node_id, b.depth, LEVEL.get(b.depth, f"Depth {b.depth}"),
                                   _label(b.content, b.depth), dict(b.scores), b.total_score, status,
                                   b.prune_reason or "", b.node_id in revived)
    roots = []
    for b in branches:
        node = nodes[b.node_id]
        parent = nodes.get(b.parent_id) if b.parent_id else None
        (parent.children if parent else roots).append(node)
    winner = next((n for n in nodes.values() if n.status == "selected"), None)
    by_id = {b.node_id: b for b in branches}
    cur = winner
    while cur is not None:
        cur.on_path = True
        parent_id = by_id[cur.node_id].parent_id
        cur = nodes.get(parent_id) if parent_id else None
    count: dict[int, int] = {}
    for n in nodes.values():
        count[n.depth] = count.get(n.depth, 0) + 1
    return TotTree(roots, threshold, int(cfg["beam_width"]), count,
                   sum(1 for n in nodes.values() if n.status == "pruned"), bool(revived), winner)


def _score_line(n: TotNode) -> str:
    if n.total is None:
        return ""
    s = n.scores
    parts = [f"F {s['factuality']:.2f}" if "factuality" in s else "",
             f"C {s['completeness']:.2f}" if "completeness" in s else "",
             f"L {s['logical_flow']:.2f}" if "logical_flow" in s else ""]
    return " · ".join(p for p in parts if p) + f" → {n.total:.2f}"


def tot_html(tree: TotTree) -> str:
    """The tree as plain HTML for the static run report (escaped; no scripts)."""
    if tree.empty:
        return '<p class="muted">No Tree-of-Thought branches in this run.</p>'
    e = _html.escape

    def node(n: TotNode) -> str:
        cls = f"tot-node {n.status}" + (" path" if n.on_path else "")
        bits = [f'<span class="tot-level">{e(n.level)}</span>',
                f'<span class="tot-status {n.status}">{e(STATUS_TEXT[n.status])}</span>']
        if n.revived:
            bits.append('<span class="tot-status revived">revived by backtrack</span>')
        body = f'<div class="tot-label">{e(n.label) or "<i>(no text)</i>"}</div>'
        score = _score_line(n)
        if score:
            body += f'<div class="tot-score">{e(score)}</div>'
        if n.reason:
            body += f'<div class="tot-reason">{e(n.reason)}</div>'
        kids = "".join(f"<li>{node(c)}</li>" for c in n.children)
        return (f'<div class="{cls}"><div>{"".join(bits)}</div>{body}</div>'
                + (f'<ul class="tot-tree">{kids}</ul>' if kids else ""))

    items = "".join(f"<li>{node(r)}</li>" for r in tree.roots)
    return (f'<p>{e(tree.summary())}. Scores: F factuality, C completeness, L logical flow → weighted total; '
            f'below {tree.threshold:.2f} is pruned; the beam keeps the best {tree.beam} at each depth.</p>'
            f'<ul class="tot-tree root">{items}</ul>')


REPORT_CSS = """
.tot-tree { list-style: none; margin: 0; padding-left: 22px; border-left: 1px solid #c9ccd1; }
.tot-tree.root { border-left: none; padding-left: 0; }
.tot-tree > li { position: relative; margin: 8px 0; }
.tot-tree:not(.root) > li::before { content: ""; position: absolute; left: -22px; top: 18px; width: 18px; border-top: 1px solid #c9ccd1; }
.tot-node { display: inline-block; max-width: 760px; border: 1px solid #c9ccd1; border-radius: 8px; padding: 6px 10px; }
.tot-node.pruned { opacity: .6; } .tot-node.path { border: 2px solid #2f7d4f; }
.tot-level { font-weight: 600; margin-right: 6px; }
.tot-status { font-size: .75rem; border: 1px solid currentColor; border-radius: 99px; padding: 0 6px; margin-right: 4px; }
.tot-status.selected { color: #2f7d4f; } .tot-status.pruned { color: #a33; } .tot-status.kept, .tot-status.passed { color: #2f5d8a; }
.tot-status.scoring { color: #9a6a00; } .tot-status.revived { color: #8a4f9e; }
.tot-label { margin-top: 3px; } .tot-score { font-size: .8rem; color: #555; margin-top: 2px; font-family: ui-monospace, Menlo, monospace; }
.tot-reason { font-size: .8rem; color: #a33; margin-top: 2px; }
"""
