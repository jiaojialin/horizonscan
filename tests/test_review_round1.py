"""Regression tests for the first agy review of PR #1."""
from datetime import datetime, timedelta, timezone

import pytest
from fakes import FakeLLM, fixture_items
from helpers import approve, clients, make_profile, new_run, window

from horizonscan.guardrails.output_checks import CheckReport, check_claim, numbers_in, number_supported
from horizonscan.ingestion.http import PoliteFetcher
from horizonscan.ingestion.worker import Worker
from horizonscan.pipeline import Pipeline
from horizonscan.review.queue import edit_claim
from horizonscan.schemas import Branch, Chunk, Claim, Digest, Item, Run
from horizonscan.storage import get_storage
from horizonscan.synthesis.controller import BeamController
from horizonscan.synthesis.mcp_server import LocalBranches


@pytest.fixture
def no_parse(monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)


def _evidence(fake_llm, cfg):
    from horizonscan.analysis.clustering import cluster
    from horizonscan.retrieval.planner import RetrievalPlanner
    from horizonscan.synthesis.generator import evidence_payload

    cfg["retrieval"]["relevance_gate"] = 0.05
    p = make_profile()
    plan = approve(p)
    run = new_run(p)
    get_storage().put(run)
    s, e = window()
    res = Worker(clients=clients(), use_docling=False).ingest(p, plan, run, s, e)
    out = RetrievalPlanner(p, run).retrieve(cluster(run, res.new_item_ids))
    chunks = {c["chunk_id"]: {**c, "publisher": ""} for c in out.chunks}
    ths = [{"theme_id": ev.theme.theme_id, "label": ev.theme.label, "size": ev.theme.size, "growth": ev.theme.growth,
            "chunk_ids": [c["chunk_id"] for c in ev.chunks]} for ev in out.evidence]
    return run, evidence_payload(ths, chunks), set(chunks)


def test_failed_drafts_are_never_revived_or_returned(fake_llm, no_parse, cfg):
    run, evidence, ids = _evidence(fake_llm, cfg)
    cfg["tot"]["llm_call_budget"] = 40
    fake_llm.fake.draft_scores = (0.3, 0.3, 0.3)
    res = BeamController(run, evidence, ids, branches=LocalBranches(get_storage())).search()
    assert res.best is None and res.backtracked
    nodes = res.nodes
    assert not [n for n in nodes if n.depth == 3 and n.status != "pruned"]
    revived = [n for n in nodes if "revived" in (n.prune_reason or "")]
    assert revived and all(n.depth < 3 for n in revived)


def test_beam_after_backtrack_uses_only_new_children(fake_llm, no_parse, cfg):
    run, evidence, ids = _evidence(fake_llm, cfg)
    cfg["tot"]["llm_call_budget"] = 40
    fake_llm.fake.draft_scores = (0.3, 0.3, 0.3)
    res = BeamController(run, evidence, ids, branches=LocalBranches(get_storage())).search()
    by_id = {n.node_id: n for n in res.nodes}
    revived = next(n for n in res.nodes if "revived" in (n.prune_reason or ""))
    from horizonscan.schemas import TraceRecord

    backtrack_at = next(t.created_at for t in get_storage().find(TraceRecord, run_id=run.run_id)
                        if t.step == "tot_backtrack")
    after = sorted((n for n in res.nodes if n.created_at > backtrack_at and n.depth == 3),
                   key=lambda n: n.created_at)
    assert after, "drafts are expanded after the backtrack"
    for d in after:  # every draft after the backtrack descends from the revived branch
        parent = by_id[d.parent_id]
        assert parent.node_id == revived.node_id or parent.parent_id == revived.node_id


def test_numbers_at_sentence_end_and_paper_ids():
    assert numbers_in("It reaches 62.3. Memory falls 41%.") == ["62.3", "41"]
    assert number_supported("16", ["supports up to 16."])
    chunks = {"arxiv:2511.00001#0": {"chunk_id": "arxiv:2511.00001#0", "text": "MemShare cuts memory use by 41%.",
                                     "meta": {"item_id": "arxiv:2511.00001", "source_type": "paper", "title": "M"}}}
    rep = CheckReport()
    ok = check_claim("Paper 2511.00001 cuts memory use by 41%.", ["arxiv:2511.00001#0"], chunks, None, rep)
    assert ok.check_result != "dropped"
    bad = check_claim("It reaches 99.1.", ["arxiv:2511.00001#0"], chunks, None, rep)
    assert bad.check_result == "dropped"


def test_fetch_cache_serves_second_profile_without_refetch(isolated, monkeypatch):
    calls = []

    class Resp:
        status_code, text, content = 200, "<html><body><p>cached page</p></body></html>", b""

    class C:
        def get(self, url):
            calls.append(url)
            return Resp()
    monkeypatch.setattr("horizonscan.ingestion.http.client", lambda: C())
    f1, f2 = PoliteFetcher(), PoliteFetcher()
    monkeypatch.setattr(PoliteFetcher, "allowed", lambda self, url: True)
    monkeypatch.setattr(PoliteFetcher, "delay_for", lambda self, url: 0)
    assert "cached page" in f1.fetch("https://example.org/post")
    assert "cached page" in f2.fetch("https://example.org/post")
    assert calls == ["https://example.org/post"]


def test_second_profile_reuses_chunks_and_counts_them(fake_llm, no_parse):
    p1 = make_profile()
    p2 = make_profile(id="mas-memory-2")
    s, e = window()
    for p in (p1, p2):
        plan = approve(p)
        run = new_run(p)
        get_storage().put(run)
        res = Worker(clients=clients(), use_docling=False).ingest(p, plan, run, s, e)
    assert res.chunks_added == 0 and res.chunks_reused > 0


def test_released_chunk_joins_next_run(fake_llm, no_parse):
    p = make_profile()
    plan = approve(p)
    s, e = window()
    run = new_run(p)
    get_storage().put(run)
    w = Worker(clients=clients(), use_docling=False)
    w.ingest(p, plan, run, s, e)
    held = next(c for c in get_storage().all(Chunk) if c.held_back)
    assert w.release_chunk(held.chunk_id, p.id)
    run2 = new_run(p)
    get_storage().put(run2)
    res2 = w.ingest(p, plan, run2, s, e)
    assert held.item_id in res2.new_item_ids
    assert w.ingest(p, plan, new_run(p), s, e).new_item_ids == []


def test_edited_announcement_claim_names_company(isolated):
    item = next(i for i in fixture_items() if i.source_type == "announcement")
    get_storage().put(item)
    chunk = Chunk(chunk_id=item.item_id + "#0", item_id=item.item_id, text=item.text, source=item.source,
                  source_type=item.source_type, title=item.title, url=item.url)
    get_storage().put(chunk)
    claim = Claim(text="x", chunk_ids=[chunk.chunk_id], digest_id="d")
    get_storage().put(claim)
    edited = edit_claim(claim.claim_id, "Agents in one team can read and write a shared memory store.")
    assert edited.text.startswith("OpenAI says")


def test_report_link_works_for_run_failed_before_digest(fake_llm, keys):
    from horizonscan.web.app import create_app

    p = make_profile()
    run = Pipeline(worker=Worker(clients=clients()), notify=False).run(p)  # no approved plan
    assert run.status == "failed" and not get_storage().find(Digest, run_id=run.run_id)
    client = create_app(start_scheduler=False).server.test_client()
    assert client.get(f"/report/{run.run_id}").status_code == 200
