"""Each test's vector store is closed afterwards, so a full run does not pile up chromadb threads."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from horizonscan.retrieval import store as store_mod


def _os_threads() -> int:
    """Threads the OS counts for this process (chromadb's are Rust threads, which Python does not see)."""
    task = Path("/proc/self/task")
    if task.exists():
        return len(list(task.iterdir()))
    if sys.platform == "darwin":
        out = subprocess.check_output(["ps", "-M", "-p", str(os.getpid())], text=True)
        return len(out.splitlines()) - 1
    pytest.skip("no way to count OS threads here")


def test_closing_a_store_stops_its_threads(tmp_path):
    store_mod.VectorStore(tmp_path / "warm").close()  # one-off threads chromadb keeps for the process
    before = _os_threads()
    for i in range(5):
        s = store_mod.VectorStore(tmp_path / str(i))
        s.close()
        s.close()  # a second close is a no-op
    assert _os_threads() - before < 13  # unclosed, five stores would add about 65
