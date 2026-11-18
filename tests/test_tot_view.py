"""The Tree-of-Thought search drawn as a tree (Runs page and run report), and agents named per stage."""
from __future__ import annotations

import pytest
from helpers import approve, clients, make_profile

from horizonscan.ingestion.worker import Worker
from horizonscan.observability.tot import tot_html, tot_tree
from horizonscan.pipeline import Pipeline
from horizonscan.schemas import Branch, Run, TraceRecord
from horizonscan.storage import get_storage
from horizonscan.synthesis.mcp_server import LocalBranches
from horizonscan.web.pages.runs import flow_view, stage_timeline, tot_view


@pytest.fixture
def no_parse(monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)


def test_a_real_run_draws_its_search_tree(fake_llm, no_parse, cfg, keys):
    cfg["retrieval"]["relevance_gate"] = 0.05
    p = make_profile()
    approve(p)
    run = Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                   notify=False).run(p)
    tree = tot_tree(run.run_id)
    assert tree.count[1] == 3 and tree.count.get(3)  # 3 outlines, and drafts at depth 3
    assert tree.winner is not None and tree.winner.depth == 3
    path = [n for n in _walk(tree.roots) if n.on_path]
    assert [n.depth for n in sorted(path, key=lambda n: n.depth)] == [1, 2, 3]  # outline → mapping → draft
    assert all(n.total is not None for n in _walk(tree.roots))
    assert "kept" not in {n.status for n in _walk(tree.roots)}  # a finished run: passed, not chosen
    page = str(tot_view(run))
    assert "Tree-of-Thought search (inside synthesize)" in page and "selected" in page and "F " in page
    report = tot_html(tree)
    assert "tot-tree root" in report and "Outline" in report and "Draft" in report

    nodes = {n["stage"]: n for n in stage_timeline(run)}
    assert set(nodes["synthesize"]["agents"]) == {"thought_generator", "critic"}
    assert set(nodes["retrieve"]["agents"]) <= {"retrieval_planner"}
    flow = str(flow_view(run))
    assert "Thought Generator · " in flow and "Critic · " in flow and "a run has three" in flow


def _walk(nodes):
    for n in nodes:
        yield n
        yield from _walk(n.children)


def test_every_branch_state_is_shown(cfg):
    st = get_storage()
    run = Run(profile_id="p", status="running", stage="synthesize")
    st.put(run)
    o1 = Branch(run_id=run.run_id, depth=1, content={"angle": "By product"}, total_score=0.8,
                scores={"factuality": 0.8, "completeness": 0.8, "logical_flow": 0.8})
    o2 = Branch(run_id=run.run_id, depth=1, content={"angle": "By price"}, total_score=0.6, status="pruned",
                prune_reason="below the threshold 0.72")
    m1 = Branch(run_id=run.run_id, depth=2, parent_id=o1.node_id, content={"angle": "Agents mapped"}, status="pruned",
                total_score=0.65, prune_reason="below the threshold 0.72")
    m2 = Branch(run_id=run.run_id, depth=2, parent_id=o2.node_id, content={"angle": "Prices mapped"})
    for b in (o1, o2, m1, m2):
        st.put(b)
    st.put(TraceRecord(run_id=run.run_id, step="tot_backtrack", agent="controller", input_ids=[o2.node_id]))
    tree = tot_tree(run.run_id)
    by = {n.label: n for n in _walk(tree.roots)}
    assert by["By product"].status == "kept" and by["By price"].status == "pruned" and by["By price"].revived
    assert by["Prices mapped"].status == "scoring" and tree.backtracked and tree.winner is None
    assert tree.summary().startswith("2 outlines → 2 mappings · 2 pruned · backtracked once")
    page = str(tot_view(run))
    assert "revived by backtrack" in page and "being scored" in page and "below the threshold 0.72" in page
    assert "<script" not in tot_html(tot_tree(run.run_id))


def test_report_escapes_branch_text(cfg):
    st = get_storage()
    run = Run(profile_id="p", status="delivered")
    st.put(run)
    st.put(Branch(run_id=run.run_id, depth=1, content={"angle": "<script>alert(1)</script> tricky"}, total_score=0.9))
    out = tot_html(tot_tree(run.run_id))
    assert "<script>" not in out and "&lt;script&gt;" in out
