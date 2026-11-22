"""The AI pre-label job logs to its own file, shown under its button, not in the evaluation log."""
from __future__ import annotations

from horizonscan.web.pages import evaluation as page


class Proc:
    def __init__(self, done=False):
        self.done = done

    def poll(self):
        return 0 if self.done else None


def test_prelabel_logs_to_its_own_file_and_shows_under_its_button(monkeypatch, tmp_path):
    monkeypatch.setattr(page, "data_dir", lambda: tmp_path)
    (tmp_path / page.LOG).write_text("10:00 horizonscan.eval INFO snapshot: harvesting fm\n")
    (tmp_path / page.PRELABEL_LOG).write_text("".join(
        f"10:0{i} horizonscan.eval INFO AI pre-label {i}/9 (gemini-4-argon): supported\n" for i in range(1, 10))
        + "10:10 httpx INFO HTTP Request: POST https://generativelanguage\n")
    assert "AI pre-label" not in page._log_tail()
    text, style = page._prelabel_log()
    assert text.count("AI pre-label") == 8 and "9/9" in text and "1/9" not in text and "httpx" not in text
    assert style["display"] == "block"
    (tmp_path / page.PRELABEL_LOG).unlink()
    assert page._prelabel_log()[1]["display"] == "none"  # hidden until the job writes something


def test_one_job_at_a_time(monkeypatch):
    monkeypatch.setattr(page, "_prelabel_proc", Proc())
    monkeypatch.setattr(page, "_proc", None)
    assert page._busy() and not page._running()
    assert "AI pre-label is running" in page._start(replay=True)
    monkeypatch.setattr(page, "_prelabel_proc", Proc(done=True))
    monkeypatch.setattr(page, "_proc", Proc())
    assert "An evaluation is running" in page._start_prelabel()
