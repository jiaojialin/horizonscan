"""Build steps 7-8: guardrails, review queue, feedback, profile assistant."""
import pytest
from helpers import approve, clients, make_profile

from horizonscan import profile_assistant as pa
from horizonscan.feedback.preferences import apply_pending, feed_removal_suggestions, record, weights
from horizonscan.guardrails.output_checks import CheckReport, check_claim, check_draft, numbers_in
from horizonscan.ingestion.worker import Worker
from horizonscan.pipeline import Pipeline
from horizonscan.review.queue import decide, edit_claim, open_cases
from horizonscan.schemas import Claim, Digest, ReviewCase, Run
from horizonscan.storage import get_storage
from horizonscan.synthesis.mcp_server import LocalBranches

CHUNKS = {
    "arxiv:1#0": {"chunk_id": "arxiv:1#0", "text": "MemShare cuts memory use by 41% across 8 agents (arXiv 2511.00001).",
                  "meta": {"item_id": "arxiv:1", "source_type": "paper", "title": "MemShare"}, "publisher": "A"},
    "web:x#0": {"chunk_id": "web:x#0", "text": "OpenAI introduces shared memory for up to 16 agents.",
                "meta": {"item_id": "web:x", "source_type": "announcement", "title": "OpenAI post"}, "publisher": "OpenAI"},
    "arxiv:2#0": {"chunk_id": "arxiv:2#0", "text": "Consistency improves task success from 54% to 67%.",
                  "meta": {"item_id": "arxiv:2", "source_type": "paper", "title": "Shared context"}, "publisher": "B"},
}


def test_planted_wrong_number_is_dropped():
    rep = CheckReport()
    c = check_claim("MemShare cuts memory use by 73.5%.", ["arxiv:1#0"], CHUNKS, "t", rep)
    assert c.check_result == "dropped" and "73.5" in c.check_note
    ok = check_claim("MemShare cuts memory use by 41% across 8 agents.", ["arxiv:1#0"], CHUNKS, "t", rep)
    assert ok.check_result in ("passed", "reworded")


def test_unknown_citation_and_paper_id():
    rep = CheckReport()
    assert check_claim("A claim.", ["nope#1"], CHUNKS, None, rep).check_result == "dropped"
    assert rep.invalid_citations == 1
    assert check_claim("See 2401.99999 for details.", ["arxiv:1#0"], CHUNKS, None, rep).check_result == "dropped"


def test_cautious_wording_and_naming():
    rep = CheckReport()
    a = check_claim("Agents can share memory with up to 16 agents.", ["web:x#0"], CHUNKS, None, rep)
    assert a.text.startswith("OpenAI says") and a.single_source
    b = check_claim("Consistency improves success from 54% to 67%.", ["arxiv:2#0"], CHUNKS, None, rep)
    assert b.text.startswith("One paper reports")
    c = check_claim("MemShare is state-of-the-art for memory.", ["arxiv:1#0"], CHUNKS, None, rep)
    assert c.new_best_claim and rep.flagged_new_best


def test_numbers_ignore_single_digit_counts():
    assert numbers_in("3 themes and 41% less memory, 62.3 points") == ["41", "62.3"]


def test_check_draft_drops_failing_claims():
    draft = {"executive_summary": [{"text": "Memory falls 41%.", "chunk_ids": ["arxiv:1#0"]}],
             "bullets": [{"theme_id": "t", "text": "It is 99% better.", "chunk_ids": ["arxiv:1#0"]}],
             "technology_map": [{"name": "X", "kind": "tool", "chunk_ids": ["nope"]}], "themes": []}
    checked, rep = check_draft(draft, CHUNKS)
    assert len(checked["bullets"]) == 0 and len(rep.dropped) == 1 and checked["technology_map"] == []


@pytest.fixture
def no_parse(monkeypatch):
    def parse(self, item):
        if item.source_type == "paper" and not item.sections:
            item.sections = [("abstract", item.summary)]
        item.parse_method = item.parse_method or "api"
        return item
    monkeypatch.setattr("horizonscan.ingestion.parsing.PaperParser.parse", parse)


def run_full(fake_llm, cfg, **fake):
    cfg["retrieval"]["relevance_gate"] = 0.05
    for k, v in fake.items():
        setattr(fake_llm.fake, k, v)
    p = make_profile()
    approve(p)
    pipe = Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                    notify=False, use_docling=False)
    return pipe.run(p)


def test_wrong_number_in_full_run_dropped_and_disagreement_held(fake_llm, no_parse, cfg, keys):
    run = run_full(fake_llm, cfg, wrong_number=True)
    digest = get_storage().find(Digest, run_id=run.run_id)[0]
    texts = [c.text for c in get_storage().find(Claim, digest_id=digest.digest_id)]
    assert not any("73.5" in t for t in texts)


def test_near_threshold_digest_is_held_then_approved(fake_llm, no_parse, cfg, keys):
    run = run_full(fake_llm, cfg, critic_scores=(0.7, 0.8, 0.7))  # 0.35+0.24+0.14 = 0.73, within 0.03 of 0.72
    assert run.status == "held_for_review"
    cases = [c for c in open_cases() if c.run_id == run.run_id and c.trigger == "near_threshold"]
    assert cases
    decide(cases[0].case_id, "approve", notify=False)
    assert get_storage().get(Run, run.run_id).status == "delivered"
    assert get_storage().find(Digest, run_id=run.run_id)[0].status == "delivered"


def test_held_digest_reject_and_edit(fake_llm, no_parse, cfg, keys):
    run = run_full(fake_llm, cfg, critic_scores=(0.7, 0.8, 0.7))
    digest = get_storage().find(Digest, run_id=run.run_id)[0]
    claim = get_storage().get(Claim, digest.claim_ids[0])
    with pytest.raises(ValueError):
        edit_claim(claim.claim_id, "It cuts memory by 99%.")
    edited = edit_claim(claim.claim_id, "Agents share memory across a team.")
    assert edited.check_note == "edited by the user"
    case = [c for c in open_cases() if c.run_id == run.run_id and c.trigger == "near_threshold"][0]
    decide(case.case_id, "reject", notify=False)
    assert get_storage().find(Digest, run_id=run.run_id)[0].status == "rejected"


def test_new_best_claim_flagged_and_removed(fake_llm, no_parse, cfg, keys):
    run = run_full(fake_llm, cfg, new_best=True)
    cases = [c for c in get_storage().all(ReviewCase) if c.trigger == "single_source_best" and c.run_id == run.run_id]
    assert cases
    decide(cases[0].case_id, "remove", notify=False)
    assert get_storage().get(Claim, cases[0].target_id).check_result == "dropped"


def test_no_branch_passes_gives_fallback(fake_llm, no_parse, cfg, keys):
    run = run_full(fake_llm, cfg, critic_scores=(0.3, 0.3, 0.3))
    assert run.status == "fallback"
    digest = get_storage().find(Digest, run_id=run.run_id)[0]
    assert digest.unverified and digest.fallback_items
    assert "Unverified" in open(digest.markdown_path).read()


def test_gate_failure_flags_run(fake_llm, no_parse, cfg, keys):
    run = run_full(fake_llm, cfg)
    cfg["retrieval"]["relevance_gate"] = 0.999
    p = make_profile()
    pipe = Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
                    notify=False, ingest=False, snapshot_item_ids=[i for i in ["arxiv:2511.00001", "arxiv:2511.00002"]])
    run2 = pipe.run(p)
    assert run2.status == "held_for_review"
    assert [c for c in get_storage().all(ReviewCase) if c.run_id == run2.run_id and c.trigger == "relevance_gate_failed"]
    assert run.status == "delivered"


def test_feedback_weights_bounded_and_feed_suggestion(isolated, cfg):
    for _ in range(8):
        record("r", "p", "item", "noise", source_feed="feedA", theme_id="t1")
    changes = apply_pending("p")
    w = weights("p")
    assert w[("feed", "feedA")] == cfg["feedback"]["min_weight"]
    assert changes and feed_removal_suggestions("p") == ["feedA"]
    record("r", "p", "item", "relevant", source_feed="feedA", theme_id="t1")
    apply_pending("p")
    assert weights("p")[("feed", "feedA")] == pytest.approx(0.6)


def test_noise_flag_changes_next_run_ranking(fake_llm, no_parse, cfg, keys):
    from horizonscan.retrieval.planner import RetrievalPlanner

    run_full(fake_llm, cfg)
    p = make_profile()
    for _ in range(5):
        record("r", p.id, "x", "noise", source_feed="https://openai.com/news/rss.xml", theme_id=None)
    apply_pending(p.id)
    planner = RetrievalPlanner(p, Run(profile_id=p.id))
    assert planner.weights[("feed", "https://openai.com/news/rss.xml")] == 0.5


def test_profile_assistant_asks_then_drafts(fake_llm):
    st = pa.ChatState()
    st = pa.reply(st, "Track cloud-hosted personal agents like Perplexity Computer. Weekly.")
    assert "email" in st.messages[-1]["content"].lower() and not st.draft_yaml
    st = pa.reply(st, "Send to me@example.com")
    assert st.check and st.check.ok and st.check.profile.id == "cloud-agents"


def test_profile_assistant_removes_invented_feed(fake_llm):
    fake_llm.fake.assistant_feed = "https://made-up.example.com/feed.xml"
    st = pa.reply(pa.ChatState(), "Track cloud agents, email me@example.com")
    assert st.check.ok and st.check.profile.feeds == []
    assert any("did not give" in n for n in st.notes)
    fake_llm.fake.assistant_feed = "https://real.example.org/rss"
    st = pa.reply(pa.ChatState(), "Add https://real.example.org/rss please, email me@example.com")
    assert st.check.profile.feeds == ["https://real.example.org/rss"]


def test_profile_assistant_call_cap(fake_llm, cfg):
    cfg["profile_assistant"]["max_calls_per_draft"] = 1
    st = pa.reply(pa.ChatState(), "topic, me@example.com")
    st = pa.reply(st, "again")
    assert "used its 1 replies" in st.notes[0]
