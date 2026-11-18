"""Build steps 9-10: scheduler, web pages with data, evaluation harness with record and replay."""
from datetime import datetime, timedelta, timezone

import pytest
from fakes import FakeLLM
from helpers import approve, clients, make_profile

from horizonscan import evaluation as ev
from horizonscan.embeddings import Embedder, hashing_embed
from horizonscan.ingestion.worker import Worker
from horizonscan.llm import LLM
from horizonscan.pipeline import Pipeline
from horizonscan.scheduler import due_profiles
from horizonscan.schemas import Digest, Run
from horizonscan.storage import get_storage
from horizonscan.synthesis.mcp_server import LocalBranches


@pytest.fixture
def no_parse(monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)


def test_scheduler_due_logic(isolated):
    p = make_profile()
    assert due_profiles() == []  # no approved plan yet
    approve(p)
    assert [x.id for x in due_profiles()] == [p.id]  # never ran: due now
    get_storage().put(Run(profile_id=p.id, status="delivered", mode="full"))
    assert due_profiles() == []
    later = datetime.now(timezone.utc) + timedelta(days=8)
    assert [x.id for x in due_profiles(now=later)] == [p.id]


def test_pages_render_with_data(fake_llm, no_parse, cfg, keys):
    from horizonscan.web.app import create_app
    from horizonscan.web.pages import digests, evaluation, profiles, review, runs, setup

    cfg["retrieval"]["relevance_gate"] = 0.05
    fake_llm.fake.critic_scores = (0.7, 0.8, 0.7)  # held for review, so the Review page has a case
    p = make_profile()
    approve(p)
    run = Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                   notify=False).run(p)
    d = get_storage().find(Digest, run_id=run.run_id)[0]
    create_app(start_scheduler=False)
    assert digests.render(d.digest_id)
    assert digests.layout(f"?digest={d.digest_id}")
    assert review.cases_view() and not isinstance(review.cases_view(), type(None))
    assert runs.history_view() and runs.charts_view()
    assert profiles.profile_table() and profiles.plan_view(p.id)
    for mod in (setup, profiles, review, runs, evaluation):
        assert mod.layout("")


def test_email_compose_names_outcome(fake_llm, no_parse, cfg, keys):
    from horizonscan.notify.email import compose, send

    cfg["retrieval"]["relevance_gate"] = 0.05
    p = make_profile()
    approve(p)
    run = Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                   notify=False).run(p)
    d = get_storage().find(Digest, run_id=run.run_id)[0]
    subject, body = compose(p.name, run, d, get_storage())
    assert subject == f"[HorizonScan] {p.name}: Digest ready"
    assert "Executive summary" in body and "http://127.0.0.1:8050/digests?digest=" in body
    assert send("me@example.com", subject, body) == "skipped: SMTP not set up"


def test_evaluation_record_then_replay(isolated, cfg, keys, monkeypatch, tmp_path):
    monkeypatch.setattr(ev, "paths", lambda: {"eval": ev.eval_dir(), "snapshot": tmp_path / "snap",
                                              "replay": tmp_path / "replay", "results": tmp_path / "results",
                                              "examples": tmp_path / "examples", "work": tmp_path / "work"})
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse",
                        lambda self, item: (setattr(item, "parse_method", item.parse_method or "api") or item))
    monkeypatch.setattr("horizonscan.synthesis.mcp_server.BranchClient", LocalBranches)

    def patched_reload():
        from horizonscan.config import get_config
        get_config.cache_clear()
        c = get_config()
        c["retrieval"]["relevance_gate"] = 0.05
        return c
    monkeypatch.setattr(ev, "reload_config", patched_reload)
    rp = tmp_path / "replay"
    rp.mkdir()
    rec = ev.Recording(False, llm_factory=lambda: LLM(mode="record", backend=FakeLLM(), replay_path=rp / "llm.jsonl"),
                       embed_factory=lambda: Embedder(mode="record", backend=hashing_embed,
                                                      replay_path=rp / "embeddings.jsonl"))
    out = ev.run_evaluation(replay=False, rec=rec, source_clients=clients(), topics=["multi-agent-memory"])
    by = {r["config"]: r for r in out["runs"]}
    assert by["C"]["status"] in ("delivered", "held_for_review")
    assert by["C"]["valid_citations"] == by["C"]["citations"] > 0
    assert by["A"]["valid_citations"] < by["A"]["citations"]  # the baseline cites an ID that is not in the snapshot
    faults = {f["test"]: f["passed"] for f in out["faults"]}
    assert faults == {"source_failure": True, "off_topic": True, "planted_instruction": True,
                      "planted_wrong_number": True, "budget_hit": True}, out["faults"]
    summary = (tmp_path / "results" / "summary.md").read_text()
    assert "Fallback success: 100% (5/5)" in summary and "| C. Full HorizonScan |" in summary
    assert (tmp_path / "results" / "claims_to_label.csv").exists()
    assert (tmp_path / "examples" / "C" / "multi-agent-memory.md").exists()

    # Replay: no backend at all, same results.
    rep = ev.Recording(True)
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.delenv("GEMINI_API_KEY")
    again = ev.run_evaluation(replay=True, rec=rep, topics=["multi-agent-memory"])
    assert [(r["config"], r["status"], r["claims"], r["valid_citations"]) for r in again["runs"]] == \
        [(r["config"], r["status"], r["claims"], r["valid_citations"]) for r in out["runs"]]
    assert {f["test"]: f["passed"] for f in again["faults"]} == faults


def test_interrupted_run_does_not_block_schedule(isolated):
    from horizonscan.runner import active_run, profile_lock

    p = make_profile()
    old = Run(profile_id=p.id, status="queued", started_at=datetime.now(timezone.utc) - timedelta(hours=1))
    get_storage().put(old)
    with profile_lock(p.id):  # a live worker holds the lock: the run is active
        assert active_run(p.id).run_id == old.run_id
    assert active_run(p.id) is None  # no worker: marked interrupted
    assert get_storage().get(Run, old.run_id).status == "failed"
    fresh = Run(profile_id=p.id, status="queued")
    get_storage().put(fresh)
    assert active_run(p.id).run_id == fresh.run_id  # within the grace period
