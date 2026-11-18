"""Build steps 4-6: Retrieval Planner, branch-state MCP server, ToT synthesis, end to end."""
import numpy as np
import pytest
from fakes import FakeLLM
from helpers import approve, clients, make_profile, new_run, window

from horizonscan import llm as llm_mod
from horizonscan.analysis.clustering import cluster
from horizonscan.ingestion.worker import Worker
from horizonscan.pipeline import Pipeline
from horizonscan.retrieval.planner import RetrievalPlanner, mmr
from horizonscan.schemas import Branch, Claim, Digest, Run
from horizonscan.storage import get_storage
from horizonscan.synthesis.controller import BeamController
from horizonscan.synthesis.mcp_server import BranchClient, LocalBranches


@pytest.fixture
def no_parse(monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)


def ingested(fake_llm):
    p = make_profile()
    plan = approve(p)
    run = new_run(p)
    get_storage().put(run)
    s, e = window()
    res = Worker(clients=clients(), use_docling=False).ingest(p, plan, run, s, e)
    return p, run, res


def test_mmr_per_item_cap():
    v = np.eye(4, dtype=np.float32)
    cands = [{"chunk_id": f"c{i}", "meta": {"item_id": "same" if i < 3 else "other"}, "rank_score": 1 - i * 0.01,
              "embedding": v[i]} for i in range(4)]
    chosen = mmr(cands, 4, 0.7, 2)
    assert [c["chunk_id"] for c in chosen] == ["c0", "c1", "c3"]


def test_retrieval_gate_pass_and_fail(fake_llm, no_parse, cfg):
    p, run, res = ingested(fake_llm)
    themes = cluster(run, res.new_item_ids)
    assert themes and all(t.label for t in themes)
    cfg["retrieval"]["relevance_gate"] = 0.05
    out = RetrievalPlanner(p, run).retrieve(themes)
    assert out.evidence and all(len(ev.chunks) <= 5 for ev in out.evidence)
    cfg["retrieval"]["relevance_gate"] = 0.999
    out = RetrievalPlanner(p, run, worker=None).retrieve(themes)
    assert out.all_dropped
    assert all(ev.rephrases <= 3 for ev in out.dropped)
    assert any(ev.rephrases == 3 for ev in out.dropped)


def test_mcp_server_over_stdio(isolated):
    client = BranchClient(get_storage())
    try:
        assert set(client.tools()) == {"create_node", "record_score", "prune_node", "get_active_beam"}
        a = client.create_node("r1", 1, {"angle": "a"})["node_id"]
        b = client.create_node("r1", 1, {"angle": "b"})["node_id"]
        client.record_score(a, {"factuality": 0.9}, 0.85, 1.0)
        client.record_score(b, {"factuality": 0.3}, 0.40, 1.0)
        client.prune_node(b, "below threshold")
        beam = client.get_active_beam("r1", 1)
        assert [n["node_id"] for n in beam] == [a]
        assert get_storage().get(Branch, b).prune_reason == "below threshold"
    finally:
        client.close()


def evidence_and_ids(fake_llm, no_parse, cfg):
    cfg["retrieval"]["relevance_gate"] = 0.05
    p, run, res = ingested(fake_llm)
    themes = cluster(run, res.new_item_ids)
    out = RetrievalPlanner(p, run).retrieve(themes)
    from horizonscan.synthesis.generator import evidence_payload

    chunks = {c["chunk_id"]: {**c, "publisher": ""} for c in out.chunks}
    ths = [{"theme_id": ev.theme.theme_id, "label": ev.theme.label, "size": ev.theme.size, "growth": ev.theme.growth,
            "chunk_ids": [c["chunk_id"] for c in ev.chunks]} for ev in out.evidence]
    return run, evidence_payload(ths, chunks), set(chunks)


def test_tot_within_budget(fake_llm, no_parse, cfg):
    run, evidence, ids = evidence_and_ids(fake_llm, no_parse, cfg)
    res = BeamController(run, evidence, ids, branches=LocalBranches(get_storage())).search()
    assert res.best is not None and res.best.depth == 3 and res.best.status == "selected"
    assert res.calls <= 20
    # 1 outline call + 3 scores, 2 mapping calls + 4 scores, 2 draft calls + 2 scores
    assert res.calls == 14
    pruned = [n for n in res.nodes if n.status == "pruned"]
    assert pruned and all(n.prune_reason for n in pruned)


def test_tot_prunes_low_scores_and_backtracks(fake_llm, no_parse, cfg):
    run, evidence, ids = evidence_and_ids(fake_llm, no_parse, cfg)
    fake_llm.fake.critic_scores = (0.5, 0.5, 0.5)
    res = BeamController(run, evidence, ids, branches=LocalBranches(get_storage())).search()
    assert res.backtracked and res.best is None


def test_tot_budget_hit_returns_best_so_far(fake_llm, no_parse, cfg):
    run, evidence, ids = evidence_and_ids(fake_llm, no_parse, cfg)
    cfg["tot"]["llm_call_budget"] = 12
    res = BeamController(run, evidence, ids, branches=LocalBranches(get_storage())).search()
    assert res.budget_hit and res.best is not None and res.best.depth == 3


def test_end_to_end_run_writes_digest(fake_llm, no_parse, cfg, keys):
    cfg["retrieval"]["relevance_gate"] = 0.05
    p = make_profile()
    approve(p)
    pipe = Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                    notify=False, use_docling=False)
    run = pipe.run(p)
    assert run.status == "delivered", run.error
    digest = get_storage().find(Digest, run_id=run.run_id)[0]
    md = open(digest.markdown_path).read()
    assert "## Executive summary" in md and "## Technology map" in md and "## Sources" in md
    assert run.llm_calls <= 60
    claims = get_storage().find(Claim, digest_id=digest.digest_id)
    assert claims and all(c.chunk_ids for c in claims)
    assert (open(digest.report_path).read()).startswith("<!doctype html>")


def test_unconfirmed_plan_stops_before_harvest(fake_llm, keys):
    p = make_profile()
    cl = clients()
    run = Pipeline(worker=Worker(clients=cl), notify=False).run(p)
    assert run.status == "failed" and "approved search plan" in run.error
    assert all(c.calls == 0 for c in cl.values())
    from horizonscan.schemas import Alert

    assert [a.kind for a in get_storage().find(Alert, run_id=run.run_id)] == ["unconfirmed_plan"]
