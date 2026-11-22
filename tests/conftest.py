"""Every test runs offline in its own data directory, with a fake LLM and the hashing embedder."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_SESSION = Path(tempfile.mkdtemp(prefix="horizonscan-tests-"))
os.environ["HORIZONSCAN_ENV"] = str(_SESSION / ".env")
os.environ["HORIZONSCAN_HOME"] = str(_SESSION / "home")
os.environ["HORIZONSCAN_DATA"] = str(_SESSION / "data")
os.environ["HORIZONSCAN_PROFILES"] = str(_SESSION / "profiles")
os.environ["HORIZONSCAN_SECRET_STORE"] = "file"  # tests never touch the real keychain
os.environ["HORIZONSCAN_SECRETS_DIR"] = str(_SESSION / "secrets")
for k in ["ANTHROPIC_API_KEY", "GEMINI_API_KEY", "YOUTUBE_API_KEY", "ARTIFICIAL_ANALYSIS_API_KEY", "GITHUB_TOKEN",
          "HF_TOKEN", "SEMANTIC_SCHOLAR_API_KEY", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"]:
    os.environ.pop(k, None)
sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

from horizonscan import config, embeddings, llm, storage  # noqa: E402
from horizonscan.retrieval import store as store_mod  # noqa: E402


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("HORIZONSCAN_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("HORIZONSCAN_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("HORIZONSCAN_PROFILES", str(tmp_path / "profiles"))
    monkeypatch.setattr(config, "ENV_PATH", tmp_path / ".env")
    monkeypatch.setenv("HORIZONSCAN_SECRET_STORE", "file")
    monkeypatch.setenv("HORIZONSCAN_SECRETS_DIR", str(tmp_path / "secrets"))
    config.reset_secrets()
    config.reload_config()
    storage.set_storage(storage.Storage(tmp_path / "data" / "test.sqlite"))
    vstore = store_mod.VectorStore(tmp_path / "data" / "chroma")
    store_mod.set_store(vstore)
    embeddings.set_embedder(embeddings.Embedder(mode="fake", backend=embeddings.hashing_embed))
    yield tmp_path
    storage.set_storage(None)
    store_mod.set_store(None)
    vstore.close()  # an open client keeps its threads; ~290 of them reach macOS's 4,096-thread limit and hang
    embeddings.set_embedder(None)
    llm.set_llm(None)
    config.reset_secrets()
    config.reload_config()


@pytest.fixture
def cfg():
    """The live config dict; tests may change values (reset after each test)."""
    return config.get_config()


@pytest.fixture
def fake_llm():
    from fakes import FakeLLM

    backend = FakeLLM()
    instance = llm.LLM(mode="fake", backend=backend)
    llm.set_llm(instance)
    instance.fake = backend
    return instance


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-0000000000abcd")
    monkeypatch.setenv("GEMINI_API_KEY", "gm-test-000000000000wxyz")
