"""AI judge: a hung call times out and an empty answer moves on, so one slow model cannot stall the batch."""
from __future__ import annotations

import json

from horizonscan import eval_judge as judge_mod


class Resp:
    def __init__(self, text, reason="STOP"):
        self.text = text
        self.candidates = [type("Cand", (), {"finish_reason": reason})()]


class Models:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        a = self.answers[model].pop(0)
        if isinstance(a, Exception):
            raise a
        return a


def _good():
    return Resp(json.dumps({"label": "supported", "note": "Supported: a#0",
                            "parts": [{"part": "p", "verdict": "backed", "evidence": "a#0"}]}))


def _judge(answers):
    client = type("Client", (), {})()
    client.models = Models(answers)
    return judge_mod.GeminiJudge(client=client, models=["neon", "hydrogen"], sleep=lambda s: None)


def test_an_empty_answer_goes_to_the_next_model_without_asking_again():
    j = _judge({"neon": [Resp("", "MAX_TOKENS")], "hydrogen": [_good()]})
    assert j.judge("p")["ai_model"] == "hydrogen"
    assert j.client.models.calls == ["neon", "hydrogen"]  # no second wait on neon for the same claim


def test_two_empty_answers_in_a_row_skip_the_model_for_the_batch(caplog):
    j = _judge({"neon": [Resp("", "MAX_TOKENS"), Resp("  ")], "hydrogen": [_good(), _good(), _good()]})
    j.judge("p1")
    j.judge("p2")
    j.judge("p3")
    assert j.client.models.calls == ["neon", "hydrogen", "neon", "hydrogen", "hydrogen"]
    assert "neon" in j.dead and "MAX_TOKENS" in caplog.text


def test_a_good_answer_resets_the_empty_count():
    j = _judge({"neon": [Resp(""), _good(), Resp("")], "hydrogen": [_good(), _good()]})
    j.judge("p1")
    j.judge("p2")
    j.judge("p3")
    assert "neon" not in j.dead


def test_a_timed_out_or_reset_call_moves_the_claim_to_the_next_model():
    j = _judge({"neon": [TimeoutError("The read operation timed out"),
                         ConnectionResetError("[Errno 54] Connection reset by peer"), _good()],
                "hydrogen": [_good(), _good()]})
    assert j.judge("p1")["ai_model"] == "hydrogen"
    assert j.judge("p2")["ai_model"] == "hydrogen"
    assert j.judge("p3")["ai_model"] == "neon"  # not skipped for good: the next claim tries it again


def test_the_client_is_built_with_the_configured_timeout(monkeypatch):
    seen = {}

    class FakeClient:
        def __init__(self, api_key, http_options):
            seen["timeout"] = http_options.timeout

    from google import genai
    monkeypatch.setattr(genai, "Client", FakeClient)
    monkeypatch.setattr(judge_mod, "get_secret", lambda name: "k")
    monkeypatch.setattr(judge_mod, "get_config", lambda: {"judge": {"timeout_seconds": 90}})
    judge_mod.GeminiJudge(models=["neon"])
    assert seen["timeout"] == 90_000  # the SDK takes milliseconds
