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
    assert "Executive summary" in body and "http://127.0.0.1:8050/?digest=" in body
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
    (rp / "embeddings.jsonl.gz").write_bytes(b"stale")  # an old compressed recording
    out = ev.run_evaluation(replay=False, rec=rec, source_clients=clients(), topics=["multi-agent-memory"])
    assert not (rp / "embeddings.jsonl.gz").exists()  # a new recording replaces it
    by = {r["config"]: r for r in out["runs"]}
    assert by["C"]["status"] in ("delivered", "held_for_review")
    assert by["C"]["valid_citations"] == by["C"]["citations"] > 0
    assert by["A"]["valid_citations"] < by["A"]["citations"]  # the baseline cites an ID that is not in the snapshot
    faults = {f["test"]: f["passed"] for f in out["faults"]}
    assert faults == {"source_failure": True, "off_topic": True, "planted_instruction": True,
                      "planted_wrong_number": True, "budget_hit": True}, out["faults"]
    off = next(f for f in out["faults"] if f["test"] == "off_topic")
    assert "at most 3 per theme" in off["expected"] and "after 3 rephrases" not in off["expected"]
    summary = (tmp_path / "results" / "summary.md").read_text()
    assert "Fallback success: 100% (5/5)" in summary and "| C. Full HorizonScan |" in summary
    import csv
    with open(tmp_path / "results" / "claims_to_label.csv", newline="", encoding="utf-8") as fh:
        to_label = list(csv.DictReader(fh))
    assert to_label and all(r["cited"] for r in to_label)  # statements citing nothing are not queued
    assert all(r["cited_text"].strip() for r in to_label if r["config"] == "A")  # A shows the item, or says none
    assert (tmp_path / "examples" / "C" / "multi-agent-memory.md").exists()

    # Replay: no backend at all, same results, from gzipped recordings (how big ones are committed).
    import gzip
    for f in ("llm.jsonl", "embeddings.jsonl"):
        (rp / (f + ".gz")).write_bytes(gzip.compress((rp / f).read_bytes()))
        (rp / f).unlink()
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


def test_setup_saves_one_key_at_a_time(monkeypatch):
    """Each API key row has its own Save button; pressing one saves only that key and clears only its box."""
    import os

    for name in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)  # restored after the test

    from dash import no_update

    from horizonscan.config import KEYS
    from horizonscan.web.pages import setup

    ids = [{"type": "api-key", "name": k["name"]} for k in KEYS]
    n = len(ids)
    values = [None] * n
    a, g = [k["name"] for k in KEYS].index("ANTHROPIC_API_KEY"), [k["name"] for k in KEYS].index("GEMINI_API_KEY")
    values[a], values[g] = "sk-ant-test-1111111111wxyz", "gm-test-typed-not-saved"  # gitleaks:allow (fake)
    clicks = [None] * n
    clicks[a] = 1

    statuses, msgs, inputs, sources, notice = setup.save_key({"type": "api-key-save", "name": "ANTHROPIC_API_KEY"},
                                                      clicks, [None] * n, values, ids)
    assert os.environ["ANTHROPIC_API_KEY"].endswith("wxyz")
    assert "GEMINI_API_KEY" not in os.environ  # typed in another row, not saved
    assert inputs[a] == "" and inputs[g] is no_update  # only the saved box is cleared
    assert statuses[g] is no_update and "…wxyz" in str(statuses[a])
    assert "Saved" in str(msgs[a]) and sources is not no_update
    assert "GEMINI_API_KEY" in str(notice) and "ANTHROPIC_API_KEY" not in str(notice)

    # Enter in a box saves that key too; an empty box says so and saves nothing.
    submits = [None] * n
    submits[g] = 1
    setup.save_key({"type": "api-key", "name": "GEMINI_API_KEY"}, [None] * n, submits, values, ids)
    assert os.environ["GEMINI_API_KEY"] == "gm-test-typed-not-saved"
    clicks = [None] * n
    clicks[0] = 1
    _, msgs, _, _, _ = setup.save_key({"type": "api-key-save", "name": ids[0]["name"]}, clicks, [None] * n,
                                   [None] * n, ids)
    assert msgs[0] == "Paste a value first."
    # A re-render (no press yet) changes nothing.
    out = setup.save_key({"type": "api-key-save", "name": ids[0]["name"]}, [None] * n, [None] * n, values, ids)
    assert out[0] == [no_update] * n and out[3] is no_update


def test_setup_callbacks_register():
    from horizonscan.web.app import create_app

    app = create_app(start_scheduler=False)
    outputs = " ".join(app.callback_map)
    assert "api-key-status" in outputs and "save-result" in outputs


def test_setup_test_email_needs_smtp(monkeypatch):
    """The test button stays disabled, with a hint, until SMTP_HOST and SMTP_FROM are saved; results read plainly."""
    from dash import no_update

    from horizonscan.config import SMTP_KEYS
    from horizonscan.web.pages import setup

    for name in SMTP_KEYS:
        monkeypatch.delenv(name, raising=False)
    page = str(setup.layout(""))
    assert "smtp.gmail.com" in page and "app password" in page
    assert "id='send-test', className='btn', disabled=True" in page and "at least SMTP_HOST and SMTP_FROM" in page

    ids = [{"type": "key", "name": n} for n in SMTP_KEYS]
    values = {"SMTP_HOST": "smtp.example.com", "SMTP_FROM": "bot@example.com"}
    msg, _sources, labels, boxes, disabled, hint = setup.save_email_settings([values.get(n) for n in SMTP_KEYS], ids)
    assert msg == "Saved SMTP_HOST, SMTP_FROM." and disabled is False and hint is None
    assert "set (smtp.example.com)" in str(labels[0])
    assert boxes[0] == "" and boxes[2] is no_update  # saved boxes clear; untouched ones stay

    assert "Sent to a@b.c" in str(setup.test_email_message("a@b.c", "sent"))
    assert "not set up yet" in str(setup.test_email_message("a@b.c", "skipped: SMTP not set up"))
    assert "Enter an address" in str(setup.test_email_message(None, "skipped: no address"))
    refused = str(setup.test_email_message("a@b.c", "error: (535, 'bad credentials')"))
    assert "Check the host, port, user and password" in refused and "bad credentials" in refused


def _chat_text(component) -> str:
    return str(component)


def test_assistant_chat_says_what_happened(fake_llm):
    """Every Send ends with a status line: a question, a draft that is not saved yet, or why nothing was sent."""
    from horizonscan.web.pages.profiles import chat_turn

    empty = {"messages": [], "calls": 0, "draft": ""}
    store, log, status, draft, box, disabled = chat_turn("chat-send", "Track cloud agents. Weekly.", empty)
    assert "has a question" in _chat_text(status) and "email" in _chat_text(log).lower()
    assert box == "" and disabled is False

    store, log, status, draft, box, _ = chat_turn("chat-send", "Send to me@example.com", store)
    text = _chat_text(status)
    assert "Draft ready: cloud-agents" in text and "not saved yet" in text and "Save" in text
    assert "id: cloud-agents" in draft and len(store["messages"]) == 4


def test_assistant_chat_without_key_keeps_the_message(monkeypatch):
    from dash import no_update

    from horizonscan import llm
    from horizonscan.web.pages.profiles import chat_turn

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    llm.set_llm(llm.LLM(mode="live"))
    earlier = {"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Which topic?"}],
               "calls": 1, "draft": ""}
    store, log, status, draft, box, disabled = chat_turn("chat-send", "Track cloud agents", earlier)
    text = _chat_text(status)
    assert "Not sent" in text and "ANTHROPIC_API_KEY" in text and "Open Settings" in text
    assert "still in the box" in text
    assert box is no_update and store is no_update and draft is no_update  # nothing lost, nothing half-saved
    assert "Which topic?" in _chat_text(log) and "Track cloud agents" not in _chat_text(log)
    assert disabled is False


def test_assistant_chat_failed_reply(fake_llm, monkeypatch):
    from horizonscan import profile_assistant as pa
    from horizonscan.web.pages.profiles import chat_turn

    def boom(*a, **k):
        raise RuntimeError("overloaded")

    monkeypatch.setattr(fake_llm, "call", boom)
    _, log, status, *_ = chat_turn("chat-send", "Track agents, me@example.com", {"messages": [], "calls": 0,
                                                                                 "draft": ""})
    assert "could not reply" in _chat_text(status) and "overloaded" in _chat_text(log)
    assert pa  # imported for the fixture's LLM


def test_assistant_send_shows_message_at_once():
    """A browser-side callback puts the user's message and a Thinking line in the chat before the reply."""
    from horizonscan.web.app import create_app

    app = create_app(start_scheduler=False)
    js = [cb for cb in app.callback_map.values() if cb.get("clientside_function") or "chat-send.disabled" in str(cb)]
    assert js
    assert "Thinking" in app._inline_scripts[-1] or any("Thinking" in s for s in app._inline_scripts)


def test_profile_workflow_follows_the_profile(fake_llm, no_parse, cfg, keys):
    """The How it works strip marks each of the four steps for the picked profile and opens the next one."""
    from horizonscan.profiles import set_schedule
    from horizonscan.retrieval.search_plan import decide, make_plan
    from horizonscan.web.pages.profiles import current_step, workflow_state, workflow_view

    assert workflow_state(None)[0] == ["current", "todo", "todo", "todo"]
    p = make_profile(schedule_on=False)
    states, notes = workflow_state(None)
    assert states[0] == "current" and "Describe it" in notes[0]
    states, notes = workflow_state(p.id)
    assert states == ["done", "current", "todo", "todo"] and notes[1] == "No plan yet" and current_step(states) == 1

    plan = make_plan(p)
    assert workflow_state(p.id)[1][1] == "Review and approve"
    decide(plan.plan_id, False)
    assert workflow_state(p.id)[0][1] == "blocked"

    approve(p)
    states, notes = workflow_state(p.id)
    assert states == ["done", "done", "current", "todo"] and "run now" in notes[2] and current_step(states) == 2
    set_schedule(p.id, True)
    states, notes = workflow_state(p.id)
    assert states[2] == "done" and "Schedule on" in notes[2] and "Waiting for the first run" in notes[3]

    cfg["retrieval"]["relevance_gate"] = 0.05
    Pipeline(worker=Worker(clients=clients(), use_docling=False), branches_factory=LocalBranches,
             notify=False).run(p)
    states, notes = workflow_state(p.id)
    assert states == ["done"] * 4 and notes[3] == "1 summary: 1 ok"

    make_profile(schedule_on=True, include=["multi-agent", "agent memory"])  # a changed profile needs a new plan
    states, notes = workflow_state(p.id)
    assert states[1] == "current" and "changed" in notes[1]
    view = str(workflow_view(p.id))
    assert "Plan" in view and "Summary" in view and "→" in view and "wf-step current open" in view


def test_user_can_edit_the_plan_before_approving(fake_llm, keys):
    """Human in the loop: the planner proposes, the user edits (checked like the AI's plan) and approves."""
    from horizonscan.retrieval.search_plan import approved_plan, edit_plan, latest_plan, make_plan, plan_status
    from horizonscan.web.pages.profiles import approve_with_edits, collect_edits, plan_view

    p = make_profile()
    plan = make_plan(p, use_llm=False)
    assert plan.origin == "default"  # no AI plan in this test: labelled as the rule-based fallback
    assert "Rule-based default plan" in str(plan_view(p.id))

    queries = {"arxiv": {"terms": ["agent memory", "shared KV cache"],
                         "qualifiers": {"categories": "cs.MA,cs.XX", "language": "python"}},
               "github": {"terms": ["multi-agent framework"], "qualifiers": {"min_stars": "lots"}}}
    edited, notes = edit_plan(plan.plan_id, queries, feeds=["https://example.org/feed.xml", "not a url"])
    assert edited.origin == "edited" and edited.status == "draft" and edited.edited_at
    arxiv = edited.query_for("arxiv")
    assert arxiv.terms == ["agent memory", "shared KV cache"] and arxiv.qualifiers == {"categories": "cs.MA"}
    assert edited.query_for("github").qualifiers == {}
    assert edited.feeds == ["https://example.org/feed.xml"]
    text = " ".join(notes)
    assert "cs.XX" in text and "'language' is not a qualifier" in text and "whole number" in text and "not a url" in text
    with pytest.raises(ValueError, match="at least one search term"):
        edit_plan(plan.plan_id, {"arxiv": {"terms": [], "qualifiers": {}}})

    # The page's Approve plan button: unchanged boxes approve as is; changed boxes are saved, then approved.
    t_ids = [{"type": "plan-terms", "source": q.source} for q in edited.queries]
    t_vals = [", ".join(q.terms) for q in edited.queries]
    q_ids = [{"type": "plan-quals", "source": q.source} for q in edited.queries]
    q_vals = ["; ".join(f"{k}={v}" for k, v in q.qualifiers.items()) for q in edited.queries]
    same = collect_edits(t_ids, t_vals, q_ids, q_vals, ["https://example.org/feed.xml"])
    ok, msg, _ = approve_with_edits(p.id, *same)
    assert ok and "Plan approved." in str(msg)
    assert plan_status(p) == "approved"
    ok, msg, _ = approve_with_edits(p.id, *same)
    assert not ok and "Already approved" in str(msg)  # nothing approved: the page stays on the plan

    t_vals[0] = "agent memory, memory sharing, multi-agent LLM"
    changed = collect_edits(t_ids, t_vals, q_ids, q_vals, ["https://example.org/feed.xml"])
    ok, msg, notes = approve_with_edits(p.id, *changed)
    assert ok and not notes and "edits were saved and the plan is approved" in str(msg)
    assert approved_plan(p).query_for(edited.queries[0].source).terms[-1] == "multi-agent LLM"
    assert latest_plan(p.id).origin == "edited"


def test_refused_approval_keeps_edits_and_reports_stripped_ones(fake_llm, keys):
    """agy review of #2: a refused edit must not refresh the boxes or leave step 2; kept-edit notes stay visible."""
    from horizonscan.retrieval.search_plan import make_plan, plan_status
    from horizonscan.web.pages.profiles import approve_with_edits

    p = make_profile()
    plan = make_plan(p, use_llm=False)
    queries = {q.source: {"terms": q.terms, "qualifiers": q.qualifiers} for q in plan.queries}
    queries["arxiv"] = {"terms": [], "qualifiers": {}}
    ok, msg, _ = approve_with_edits(p.id, queries, plan.feeds)
    assert not ok and "at least one search term" in str(msg) and "still in the boxes" in str(msg)
    assert plan_status(p) == "needs approval"

    queries["arxiv"] = {"terms": ["agent memory"], "qualifiers": {"language": "python"}}
    ok, msg, notes = approve_with_edits(p.id, queries, plan.feeds)
    assert ok and notes and "not kept" in str(msg) and "'language' is not a qualifier" in str(msg)


def test_plan_messages_sit_outside_the_step_panels():
    from horizonscan.web.pages.profiles import layout

    page = layout("")
    workspace = next(c for c in page.children if getattr(c, "id", None) == "topic-workspace")
    panels = [c for c in workspace.children if getattr(c, "id", "").startswith("panel-")]
    assert panels and all("plan-result" not in str(panel) for panel in panels)
    assert "plan-result" in str(page)


def test_sidebar_order_names_and_old_links():
    """Summary first, Settings last (at the bottom); older /digests and /setup links still open the right page."""
    from horizonscan.web.app import ALIASES, PAGES

    assert [name for _, name, _ in PAGES] == ["Summary", "Topics", "Review", "Runs", "Evaluation", "Tools", "Settings"]
    assert PAGES[0][0] == "/" and PAGES[-1][0] == "/settings"
    assert ALIASES["/digests"] == "/" and ALIASES["/setup"] == "/settings"


def test_summary_lists_only_topic_profiles_with_a_summary(keys):
    from datetime import datetime, timedelta, timezone

    from helpers import make_profile

    from horizonscan.profiles import save_profile
    from horizonscan.schemas import Digest
    from horizonscan.storage import get_storage
    from horizonscan.web.pages import digests

    a = make_profile(id="has-two", name="Has two")
    b = make_profile(id="has-none", name="Has none")
    c = make_profile(id="has-one", name="Has one")
    for p in (a, b, c):
        save_profile(p, overwrite=True)
    now = datetime.now(timezone.utc)
    st = get_storage()
    st.put(Digest(profile_id="has-two", run_id="r1", created_at=now - timedelta(days=2)))
    st.put(Digest(profile_id="has-two", run_id="r2", created_at=now - timedelta(days=1)))
    st.put(Digest(profile_id="has-one", run_id="r3", created_at=now))
    assert [p.id for p in digests._profiles_with_digests()] == ["has-one", "has-two"]  # newest summary first
    page = str(digests.layout(""))
    assert "Has two" in page and "Has one" in page and "Has none" not in page


def test_summary_without_any_summary_says_how_to_get_one(keys):
    from horizonscan.web.pages import digests

    assert "No summaries yet" in str(digests.layout(""))


def test_cadence_can_be_changed_in_step_3_and_keeps_the_plan(keys):
    from helpers import approve, make_profile

    from horizonscan.profiles import load_profile
    from horizonscan.retrieval.search_plan import plan_status
    from horizonscan.web.pages import profiles as page

    p = make_profile()
    approve(p)
    assert plan_status(load_profile(p.id)) == "approved" and load_profile(p.id).cadence.value == "weekly"
    assert "cadence-pick" in str(page.schedule_view(load_profile(p.id), "approved"))
    msg, tick = page.cadence_picked(p.id, "daily", None, 3)
    assert "daily" in str(msg) and tick == 4
    after = load_profile(p.id)
    assert after.cadence.value == "daily" and plan_status(after) == "approved"  # the plan stays approved
    assert page.cadence_picked(p.id, "daily", None, 4) == (page.no_update, page.no_update)  # redraw with same value: no-op
