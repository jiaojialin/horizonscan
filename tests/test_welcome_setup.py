"""First-run setup: every page shows it until both required keys are set; each key is checked before it is saved."""
from __future__ import annotations

from horizonscan.config import missing_required_keys
from horizonscan.web.pages import welcome

IDS = [{"type": "wz-key", "name": "ANTHROPIC_API_KEY"}]


def _route(path):
    from horizonscan.web.app import create_app

    app = create_app(start_scheduler=False)
    cb = next(v for k, v in app.callback_map.items() if k.startswith("..nav.children...page.children"))
    return cb["callback"].__wrapped__(path, "")


def test_every_page_shows_the_setup_until_both_keys_are_set(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    for path in ("/", "/profiles", "/runs", "/settings"):
        nav, page = _route(path)
        assert "Welcome to HorizonScan" in str(page) and len(nav) == 1  # only the brand: no way around it
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    _, page = _route("/runs")
    assert "Welcome to HorizonScan" in str(page) and "Gemini API key" in str(page)  # one still missing
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-x")
    nav, page = _route("/runs")
    assert "Welcome to HorizonScan" not in str(page) and len(nav) > 1


def test_a_rejected_key_is_not_saved(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(welcome, "verify_key", lambda n, v: (False, "Anthropic did not accept this key."))
    steps, msgs = welcome.save_clicked(IDS[0], [1], ["sk-ant-bad"], IDS)
    assert "did not accept" in str(msgs[0])
    assert "ANTHROPIC_API_KEY" in missing_required_keys()


def test_an_accepted_key_is_saved_and_the_next_step_opens(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(welcome, "verify_key", lambda n, v: (True, ""))
    steps, _ = welcome.save_clicked(IDS[0], [1], ["sk-ant-good-1234"], IDS)
    assert missing_required_keys() == ["GEMINI_API_KEY"]
    text = str(steps)
    assert "…1234" in text and "sk-ant-good" not in text  # only the last 4 characters are shown
    assert "wz-step current" in text and "GEMINI_API_KEY" in text


def test_a_key_that_cannot_be_checked_is_saved_with_a_note(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(welcome, "verify_key", lambda n, v: (None, "Could not reach Anthropic to check the key"))
    steps, _ = welcome.save_clicked(IDS[0], [1], ["sk-ant-offline"], IDS)
    assert "ANTHROPIC_API_KEY" not in missing_required_keys()
    assert "Could not reach Anthropic" in str(steps)


def test_continue_shows_once_both_keys_are_set(keys):
    assert "wz-continue" in str(welcome.wizard())


def test_empty_paste_asks_for_the_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _, msgs = welcome.save_clicked(IDS[0], [1], ["  "], IDS)
    assert "Paste the key first" in str(msgs[0])


def test_just_review_opens_only_evaluation_and_tools_without_keys(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert "Just review the evaluation" in str(welcome.layout()) and "'/evaluation'" in str(welcome.layout())
    for path in ("/evaluation", "/tools"):
        nav, page = _route(path)
        text = str(nav)
        assert "Welcome to HorizonScan" not in str(page) and "Review only" in str(page)
        assert "Evaluation" in text and "Tools" in text and "Set up keys" in text
        assert "Summary" not in text and "Settings" not in text and "Runs" not in text  # nothing that needs keys
    assert "ev-replay" in str(_route("/evaluation")[1])
    for path in ("/", "/runs", "/settings", "/profiles"):  # everything else still shows the setup
        assert "Welcome to HorizonScan" in str(_route(path)[1])


def test_run_evaluation_without_keys_points_at_set_up_keys(monkeypatch):
    from horizonscan.web.pages import evaluation

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(evaluation, "_running", lambda: False)
    monkeypatch.setattr(evaluation, "_prelabel_running", lambda: False)
    msg = evaluation._start(replay=False)
    assert "Set up keys" in msg and "Replay needs none" in msg
    assert "Set up keys" in evaluation._start_prelabel()
