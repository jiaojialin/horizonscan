"""Build step 1: config, secrets, storage, traces, LLM wrapper, replay."""
import os
import stat

import pytest

from horizonscan import config
from horizonscan.llm import LLM, Budget, BudgetExceeded, ReplayMiss, parse_json, strict_schema
from horizonscan.schemas import Profile, TraceRecord
from horizonscan.storage import get_storage


def test_save_secrets_goes_to_private_file_outside_project(isolated, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    saved = config.save_secrets({"ANTHROPIC_API_KEY": "sk-ant-api03-secretvalue1234", "NOT_A_KEY": "x"})
    assert saved == ["ANTHROPIC_API_KEY"]
    path = isolated / "secrets" / "secrets.env"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert not config.ROOT.joinpath("secrets.env").exists()
    status = {k["name"]: k["status"] for k in config.key_status()}
    assert status["ANTHROPIC_API_KEY"] == "set (…1234)"
    assert "secretvalue" not in str(config.key_status())
    assert "secretvalue" not in config.redact("error with sk-ant-api03-secretvalue1234 inside")
    # A new process (a re-install or new version) finds the key again.
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    config.reset_secrets()
    assert config.get_secret("ANTHROPIC_API_KEY") == "sk-ant-api03-secretvalue1234"


def test_legacy_project_env_is_migrated_and_blanked(isolated, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    config.ENV_PATH.write_text("GEMINI_API_KEY=gm-legacy-key-5678\nSMTP_HOST=smtp.example.com\n")  # gitleaks:allow (fake)
    config.reset_secrets()
    assert config.get_secret("GEMINI_API_KEY") == "gm-legacy-key-5678"
    assert "gm-legacy" not in config.ENV_PATH.read_text()
    assert "gm-legacy-key-5678" in (isolated / "secrets" / "secrets.env").read_text()


def test_keychain_used_when_available_and_falls_back_when_locked(isolated, monkeypatch):
    import keyring
    from keyring.backend import KeyringBackend
    from keyring.errors import KeyringLocked

    from horizonscan.secret_store import SecretStore

    class Memory(KeyringBackend):
        priority = 10
        locked = False

        def __init__(self):
            super().__init__()
            self.data = {}

        def get_password(self, service, username):
            return self.data.get((service, username))

        def set_password(self, service, username, password):
            if self.locked:
                raise KeyringLocked("locked")
            self.data[(service, username)] = password

        def delete_password(self, service, username):
            self.data.pop((service, username), None)

    mem = Memory()
    monkeypatch.setattr(keyring, "get_keyring", lambda: mem)
    store = SecretStore("auto")
    assert store.keychain is not None and "system keyring" in store.label
    store.save({"GITHUB_TOKEN": "ghp_in_keychain_0001"})  # gitleaks:allow (fake)
    assert mem.data[("horizonscan", "GITHUB_TOKEN")] == "ghp_in_keychain_0001"
    assert not (isolated / "secrets" / "secrets.env").exists()  # the keychain held it; no file written
    mem.locked = True
    where = store.save({"HF_TOKEN": "hf_fallback_0002"})
    assert "private file" in where and store.get("HF_TOKEN") == "hf_fallback_0002"
    assert store.get("GITHUB_TOKEN") == "ghp_in_keychain_0001"


def test_env_example_lists_every_key_empty():
    text = (config.ROOT / ".env.example").read_text()
    for k in config.KEYS:
        assert f"{k['name']}=\n" in text
    assert (config.ROOT / ".gitignore").read_text().startswith("# Secrets")
    assert ".env" in (config.ROOT / ".gitignore").read_text()


def test_storage_roundtrip_and_wal(isolated):
    s = get_storage()
    p = Profile(id="abc", name="A", scope="something", first_run_window_days=7)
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


def test_replay_reads_a_gzipped_recording_when_the_plain_one_is_absent(isolated):
    import gzip

    from fakes import FakeLLM

    path = isolated / "replay.jsonl"
    a = LLM(mode="record", backend=FakeLLM(), replay_path=path).call("cluster_labeler", "some titles")
    plain = path.read_bytes()
    (isolated / "replay.jsonl.gz").write_bytes(gzip.compress(plain))
    path.unlink()
    assert LLM(mode="replay", replay_path=path).call("cluster_labeler", "some titles").text == a.text
    # The plain file, when present, wins over the gzipped copy (it is the newer recording).
    assert b"Agent memory sharing" in plain
    path.write_bytes(plain.replace(b"Agent memory sharing", b"Newer label"))
    assert "Newer label" in LLM(mode="replay", replay_path=path).call("cluster_labeler", "some titles").text
    path.unlink()
    (isolated / "replay.jsonl.gz").unlink()
    with pytest.raises(ReplayMiss, match="replay.jsonl.gz"):
        LLM(mode="replay", replay_path=path)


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
