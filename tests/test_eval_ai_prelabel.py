"""AI pre-labels: a Gemini judge suggests label, reasoning and note; only the person's confirmed label counts."""
from __future__ import annotations

import json

import pytest

from horizonscan import eval_judge as judge_mod
from horizonscan import evaluation as ev
from horizonscan.web.pages import evaluation as page


@pytest.fixture
def res(monkeypatch, tmp_path):
    p = {"eval": tmp_path, "snapshot": tmp_path / "snap", "replay": tmp_path / "replay",
         "results": tmp_path / "results", "examples": tmp_path / "examples", "work": tmp_path / "work"}
    monkeypatch.setattr(ev, "paths", lambda: p)
    monkeypatch.setattr(page, "_paths", lambda: p)
    monkeypatch.setattr(page, "_running", lambda: False)
    monkeypatch.setattr(ev, "get_config", lambda: type("C", (), {"tot": {"critic_threshold": 0.72}})())
    p["results"].mkdir(parents=True)
    return p


CLAIMS = [{"config": cfg, "topic": "fm", "claim_id": f"{cfg}{i}", "claim": f"Claim {cfg}{i}", "cited": "a#0",
           "cited_text": "a#0 · Team A\nSource text."} for cfg in "BC" for i in range(2)]


class FakeResp:
    def __init__(self, text):
        self.text = text


class FakeModels:
    """Answers per model: a list of answers (str JSON or Exception) consumed in order; prompts are recorded."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def generate_content(self, model, contents, config):
        self.calls.append((model, contents))
        a = self.answers[model].pop(0) if isinstance(self.answers.get(model), list) else self.answers[model]
        if isinstance(a, Exception):
            raise a
        return FakeResp(a)


class FakeClient:
    def __init__(self, answers):
        self.models = FakeModels(answers)


def _answer(label="not_supported", backed=(True, False)):
    return json.dumps({"label": label, "note": "Overgeneralised: x not in a#0",
                       "parts": [{"part": f"part {i}", "verdict": "backed" if b else "not_backed",
                                  "evidence": f"a#0 says {i}"} for i, b in enumerate(backed)]})


def _judge(answers, models=("gemini-4-neon", "gemini-4-argon")):
    return judge_mod.GeminiJudge(client=FakeClient(answers), models=list(models), sleep=lambda s: None)


def test_the_judge_is_blind_to_the_configuration_and_sees_every_source():
    prompt = judge_mod.claim_prompt({"config": "C", "claim": "X leads Y.", "cited": "a#0;b#0",
                                     "cited_text": "a#0 · Team\nA text." + ev.CITED_SEP + "b#0\nB text."})
    assert "X leads Y." in prompt and "a#0 · Team" in prompt and "B text." in prompt
    assert "config" not in prompt.lower() and " C " not in prompt


def test_reasoning_is_part_by_part_and_the_parts_decide_the_label():
    out = judge_mod.verdict(json.loads(_answer(label="supported", backed=(True, False))), "gemini-4-neon")
    assert out["ai_label"] == "not_supported"  # one unbacked part fails the claim, whatever the label said
    assert "✓ part 0 — a#0 says 0" in out["ai_reason"] and "✗ part 1" in out["ai_reason"]
    assert "the parts win" in out["ai_reason"] and out["ai_model"] == "gemini-4-neon"
    with pytest.raises(ValueError):
        judge_mod.verdict({"label": "supported", "parts": []}, "m")


def test_an_unknown_or_used_up_model_falls_back_to_the_next():
    j = _judge({"gemini-4-neon": RuntimeError("404 NOT_FOUND. models/gemini-4-neon is not found"),
                "gemini-4-argon": _answer()})
    assert j.judge("p")["ai_model"] == "gemini-4-argon"
    assert j.judge("p")["ai_model"] == "gemini-4-argon"
    assert [m for m, _ in j.client.models.calls].count("gemini-4-neon") == 1  # skipped after it failed once
    daily = RuntimeError("429 RESOURCE_EXHAUSTED quota GenerateRequestsPerDay exceeded")
    j = _judge({"gemini-4-neon": daily, "gemini-4-argon": _answer()})
    assert j.judge("p")["ai_model"] == "gemini-4-argon"


def test_a_brief_rate_limit_is_retried_on_the_same_model():
    j = _judge({"gemini-4-neon": [RuntimeError("429 RESOURCE_EXHAUSTED retryDelay': '2s'"), _answer()]})
    assert j.judge("p")["ai_model"] == "gemini-4-neon"


def test_no_model_left_stops_the_batch(res):
    ev.write_label_files(CLAIMS, [])
    gone = RuntimeError("404 NOT_FOUND")
    counts = judge_mod.prelabel_claims(_judge({"gemini-4-neon": gone, "gemini-4-argon": gone}))
    assert counts == {"todo": 4, "done": 0, "failed": 0}


def test_prelabel_fills_ai_fields_and_never_touches_human_labels(res):
    ev.write_label_files(CLAIMS, [])
    page._set_label("claims", "B0", "supported", "mine")
    counts = judge_mod.prelabel_claims(_judge({"gemini-4-neon": _answer()}))
    assert counts == {"todo": 3, "done": 3, "failed": 0}
    rows = {r["claim_id"]: r for r in page._rows("claims_to_label.csv", "claim_id")}
    assert (rows["B0"]["label"], rows["B0"]["note"], rows["B0"]["ai_label"]) == ("supported", "mine", "")
    assert rows["B1"]["label"] == "" and rows["B1"]["ai_label"] == "not_supported"
    assert rows["B1"]["ai_note"].startswith("Overgeneralised:") and rows["B1"]["ai_model"] == "gemini-4-neon"
    again = judge_mod.prelabel_claims(_judge({"gemini-4-neon": _answer()}))
    assert again["todo"] == 0  # already suggested: not paid for twice


def test_a_label_confirmed_while_the_judge_runs_is_kept(res):
    ev.write_label_files(CLAIMS, [])
    path = res["results"] / "claims_to_label.csv"
    page._set_label("claims", "C1", "supported", "confirmed meanwhile")
    assert not ev.update_label_row(path, "claim_id", "C1", {"ai_label": "not_supported"}, only_if_unlabelled=True)
    assert page._rows("claims_to_label.csv", "claim_id")[3]["label"] == "supported"


def test_card_shows_the_suggestion_prefilled_and_only_confirm_makes_it_a_label(res):
    ev.write_label_files(CLAIMS, [])
    judge_mod.prelabel_claims(_judge({"gemini-4-neon": _answer()}))
    card = str(page._card("claims"))
    assert "AI suggestion: not supported" in card and "AI suggestion, not confirmed yet" in card
    assert "✗ part 1" in card and "value='not_supported'" in card
    assert "value='Overgeneralised: x not in a#0'" in card and "disabled=False" in card
    assert "0 labelled, 4 to go (4 with an AI suggestion to review)" in card
    page._step("claims", "B0", "confirm", "supported", "I disagree: a#0 does say it")  # an override
    rows = {r["claim_id"]: r for r in page._rows("claims_to_label.csv", "claim_id")}
    assert (rows["B0"]["label"], rows["B0"]["ai_label"]) == ("supported", "not_supported")


def test_recompute_keeps_ai_fields(res):
    ev.write_label_files(CLAIMS, [])
    judge_mod.prelabel_claims(_judge({"gemini-4-neon": _answer()}))
    ev.write_label_files(CLAIMS, [])
    assert all(r["ai_label"] for r in page._rows("claims_to_label.csv", "claim_id"))


def _results():
    run = lambda cfg: {"config": cfg, "topic": "fm", "run_id": cfg, "status": "delivered", "llm_calls": 1,  # noqa: E731
                       "tokens": 1, "seconds": 1, "claims": 2, "citations": 2, "valid_citations": 2,
                       "escalated": False, "triggers": [], "branch_rows": [],
                       "claim_rows": [c for c in CLAIMS if c["config"] == cfg]}
    return {"replay": True, "faults": [], "runs": [run("B"), run("C")],
            "manifest": {"built_at": "x", "window_start": "2026-10-22", "window_end": "2026-11-21", "topics": {}}}


def test_summary_counts_only_confirmed_labels_and_reports_the_judge_separately(res):
    ev.write_label_files(CLAIMS, [])
    judge_mod.prelabel_claims(_judge({"gemini-4-neon": _answer()}))
    page._set_label("claims", "B0", "not_supported")  # agrees with the judge
    page._set_label("claims", "B1", "supported")  # overrides it
    text = ev.summarise(_results())
    b_row = next(line for line in text.splitlines() if line.startswith("| B. ") and "Uncited" not in line)
    assert "50% (1/2)" in b_row  # groundedness from the person's two labels only
    ai = text.split("## AI judge (pre-labels)", 1)[1]
    assert "| B. RAG, single pass | 2 | 0% (0/2) | 2 | 50% (1/2) |" in ai
    assert "| C. Full HorizonScan | 2 | 0% (0/2) | 0 | n/a (0) |" in ai
    assert "gemini-4-neon" in ai and "does not see which configuration" in ai


def test_a_rejected_key_stops_the_batch_at_once(res):
    ev.write_label_files(CLAIMS, [])
    j = _judge({"gemini-4-neon": RuntimeError("400 INVALID_ARGUMENT API_KEY_INVALID"), "gemini-4-argon": _answer()})
    counts = judge_mod.prelabel_claims(j)
    assert counts["done"] == 0 and len(j.client.models.calls) == 1  # no call per claim per model


def test_no_key_logs_and_returns_instead_of_crashing(res, monkeypatch):
    ev.write_label_files(CLAIMS, [])
    monkeypatch.setattr(judge_mod, "get_secret", lambda name: None)
    assert judge_mod.prelabel_claims() == {"todo": 4, "done": 0, "failed": 0}


def test_a_claim_labelled_before_the_judge_reaches_it_is_not_paid_for(res):
    ev.write_label_files(CLAIMS, [])
    j = _judge({"gemini-4-neon": _answer()})
    real = j.judge

    def judge_then_person_labels(prompt):
        out = real(prompt)
        if "Claim B0" in prompt:
            page._set_label("claims", "B1", "supported", "mine")  # the person confirms the next one meanwhile
        return out
    j.judge = judge_then_person_labels
    counts = judge_mod.prelabel_claims(j)
    assert counts["done"] == 3 and len(j.client.models.calls) == 3  # B1 was skipped, not judged
    b1 = next(r for r in page._rows("claims_to_label.csv", "claim_id") if r["claim_id"] == "B1")
    assert (b1["label"], b1["ai_label"]) == ("supported", "")


def test_the_summary_shows_the_ai_section_right_after_the_batch(res):
    (res["results"] / "results.json").write_text(json.dumps(_results()), encoding="utf-8")
    ev.write_label_files(CLAIMS, [])
    judge_mod.prelabel_claims(_judge({"gemini-4-neon": _answer()}))
    assert "## AI judge (pre-labels)" in (res["results"] / "summary.md").read_text()


def test_the_judge_counts_a_name_in_the_source_address_as_sourced_but_not_a_fact():
    assert "a company, product or person named there counts as sourced" in judge_mod.SYSTEM
    assert "a number, date or finding must be in the source's text" in judge_mod.SYSTEM
    prompt = judge_mod.claim_prompt({"claim": "Grok Bot acts unasked.", "cited": "web:x.com/grok-bot-acts#0",
                                     "cited_text": "web:x.com/grok-bot-acts#0 · X\nAn AI agent acts unasked."})
    assert "web:x.com/grok-bot-acts#0" in prompt  # the judge sees the address it may take the name from
