"""Build step 1: config, secrets, storage, traces, LLM wrapper, replay."""
import os
import stat

import pytest

from horizonscan import config
from horizonscan.llm import LLM, Budget, BudgetExceeded, ReplayMiss, parse_json, strict_schema
from horizonscan.schemas import Profile, TraceRecord
from horizonscan.storage import get_storage


def test_save_secrets_writes_env_600_and_shows_last4(isolated):
    saved = config.save_secrets({"ANTHROPIC_API_KEY": "sk-ant-api03-secretvalue1234", "NOT_A_KEY": "x"})
    assert saved == ["ANTHROPIC_API_KEY"]
    mode = stat.S_IMODE(os.stat(config.ENV_PATH).st_mode)
    assert mode == 0o600
    status = {k["name"]: k["status"] for k in config.key_status()}
    assert status["ANTHROPIC_API_KEY"] == "set (…1234)"
    assert "secretvalue" not in str(config.key_status())
    assert "secretvalue" not in config.redact("error with sk-ant-api03-secretvalue1234 inside")


def test_env_example_lists_every_key_empty():
    text = (config.ROOT / ".env.example").read_text()
    for k in config.KEYS:
        assert f"{k['name']}=\n" in text
    assert (config.ROOT / ".gitignore").read_text().startswith("# Secrets")


def test_storage_roundtrip_and_wal(isolated):
    s = get_storage()
    p = Profile(id="abc", name="A", scope="something", window_days=7)
    s.put(p)
    assert s.get(Profile, "abc").scope == "something"
    assert s.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_llm_counts_budget_and_traces(fake_llm):
    fake_llm.budget.set_limit("run1", "synthesis", 2)
    for _ in range(2):
        fake_llm.call("cluster_labeler", "titles", run_id="run1", stage="synthesis")
    with pytest.raises(BudgetExceeded):
        fake_llm.call("cluster_labeler", "titles", run_id="run1", stage="synthesis")
    assert fake_llm.budget.used("run1") == 2
    traces = get_storage().find(TraceRecord, run_id="run1")
    assert len(traces) == 2 and all(t.tokens_in > 0 for t in traces)


def test_run_cap(fake_llm, cfg):
    cfg["run"]["max_llm_calls"] = 3
    for _ in range(3):
        fake_llm.call("cluster_labeler", "x", run_id="r")
    with pytest.raises(BudgetExceeded):
        fake_llm.call("cluster_labeler", "x", run_id="r")


def test_record_then_replay(isolated):
    from fakes import FakeLLM

    path = isolated / "replay.jsonl"
    rec = LLM(mode="record", backend=FakeLLM(), replay_path=path)
    a = rec.call("cluster_labeler", "some titles")
    rep = LLM(mode="replay", replay_path=path)
    b = rep.call("cluster_labeler", "some titles")
    assert a.text == b.text
    with pytest.raises(ReplayMiss):
        rep.call("cluster_labeler", "different titles")
    assert "sk-ant" not in path.read_text()


def test_strict_schema_closes_objects():
    from horizonscan.synthesis.generator import Draft

    sch = strict_schema(Draft)
    assert sch["additionalProperties"] is False
    item = sch["properties"]["bullets"]["items"]
    assert item["additionalProperties"] is False and set(item["required"]) == {"theme_id", "text", "chunk_ids"}
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}


def test_budget_remaining():
    b = Budget()
    b.set_limit("r", "s", 5)
    b.add("r", "s", 10)
    assert b.remaining("r", "s") == 4
