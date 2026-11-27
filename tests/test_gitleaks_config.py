"""The secret scan's one exception: replay hashes, for the generic rule only."""
from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path

CONFIG = tomllib.loads((Path(__file__).resolve().parents[1] / ".gitleaks.toml").read_text())


def test_keeps_the_default_rules_and_has_no_file_wide_skip():
    assert CONFIG["extend"]["useDefault"] is True
    # A global allowlist with paths makes gitleaks skip the whole file, real keys included.
    assert "allowlists" not in CONFIG and "allowlist" not in CONFIG


def test_the_exception_covers_only_hashes_in_replay_files_under_the_generic_rule():
    (rule,) = CONFIG["rules"]
    assert rule["id"] == "generic-api-key"
    (allow,) = rule["allowlists"]
    assert allow["condition"] == "AND"
    path, value = re.compile(allow["paths"][0]), re.compile(allow["regexes"][0])
    assert path.search("eval/replay/embeddings.jsonl") and path.search("eval/replay/llm.jsonl")
    assert not path.search("src/horizonscan/llm.py") and not path.search("eval/replay/sub/x.jsonl")
    assert value.search(hashlib.sha256(b"request").hexdigest())  # what Recorder.key writes
    assert not value.search("Xk29Lq8ZpR4tW7vB3nM6yC1dF5gH0jK") and not value.search("sk-ant-api03-abc")
