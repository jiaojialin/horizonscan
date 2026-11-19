"""Embeddings with Gemini's gemini-embedding-001 at 1536 dimensions.

Like llm.py, it can record every request to a replay file and answer from one, so a
recorded evaluation reruns with no keys and no network. A deterministic hashing
embedder stands in for tests.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import time
from pathlib import Path
from typing import Callable, Sequence

import numpy as np

from .config import get_config, get_secret, redact
from .llm import Recorder, ReplayMiss
from .observability.trace import trace

log = logging.getLogger("horizonscan.embeddings")

EmbedFn = Callable[[list[str], str], list[list[float]]]


def normalise(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


class EmbeddingQuotaError(RuntimeError):
    """Gemini refused because a quota is used up for a long time (a daily or free-tier limit).

    Retrying would only wait and fail again, so the run stops at once with a plain explanation.
    """


QUOTA_HELP = ("Check which Google project your Gemini key belongs to at https://aistudio.google.com/apikey and "
              "link a billing account to that project (Set up billing), or paste a key from a project that "
              "already has billing. Usage and limits per project: https://ai.dev/rate-limit")
MAX_RETRY_WAIT = 120  # seconds; a 429 asking to wait longer than this is treated as a used-up quota


def retry_delay_seconds(msg: str) -> float | None:
    """The wait Gemini asks for in a 429 ("retryDelay': '38582s'"), or None."""
    m = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", msg)
    return float(m.group(1)) if m else None


def _human(seconds: float) -> str:
    h, rem = divmod(int(seconds), 3600)
    return f"{h} h {rem // 60} min" if h else f"{max(1, rem // 60)} min"


def quota_error(msg: str) -> EmbeddingQuotaError | None:
    """An EmbeddingQuotaError for a 429 that retrying cannot fix, else None (retry it)."""
    if "429" not in msg and "RESOURCE_EXHAUSTED" not in msg:
        return None
    wait = retry_delay_seconds(msg)
    daily = "PerDay" in msg or "per day" in msg.lower()
    free = "free_tier" in msg.lower() or "FreeTier" in msg
    if not (daily or free or (wait is not None and wait > MAX_RETRY_WAIT)):
        return None
    when = f" It resets in about {_human(wait)}." if wait else ""
    if free:
        text = ("Gemini's free-tier quota is used up (" + ("daily " if daily else "") + "embedding requests). "
                "Google is counting this key against the free tier, so the Google project behind the key is not "
                "on a paid plan, even if billing is set up somewhere else." + when + " " + QUOTA_HELP)
    else:
        text = "Gemini's embedding quota is used up for now." + when + " " + QUOTA_HELP
    return EmbeddingQuotaError(text)


class GeminiBackend:
    def __init__(self) -> None:
        from google import genai

        key = get_secret("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set. Paste it on the Settings page.")
        self.client = genai.Client(api_key=key)
        self._types = __import__("google.genai.types", fromlist=["types"])

    def __call__(self, texts: list[str], task: str) -> list[list[float]]:
        cfg = get_config().embeddings
        types = self._types
        for attempt in range(5):
            try:
                resp = self.client.models.embed_content(
                    model=cfg["model"],
                    contents=texts,
                    config=types.EmbedContentConfig(
                        task_type=task, output_dimensionality=int(cfg["dimensions"])
                    ),
                )
                return [list(e.values) for e in resp.embeddings]
            except Exception as exc:  # noqa: BLE001 - rate limits come back as generic errors
                msg = str(exc)
                used_up = quota_error(msg)
                if used_up is not None:  # a daily or free-tier quota: waiting minutes will not help
                    log.error("gemini quota used up: %s", redact(msg)[:300])
                    raise used_up from None
                if attempt < 4 and ("429" in msg or "RESOURCE_EXHAUSTED" in msg or "503" in msg):
                    asked = retry_delay_seconds(msg)
                    time.sleep(asked if asked is not None else 2 ** attempt * 3)
                    continue
                raise RuntimeError(redact(msg)) from exc
        raise RuntimeError("embedding failed after retries")


_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = set("""a an the and or of for to in on with by from at as is are be was were it its this that these those
we our you your they their can will not no but than then into over under about across between per via key terms
theme""".split())


def hashing_embed(texts: list[str], task: str = "", dims: int | None = None) -> list[list[float]]:
    """Deterministic bag-of-words embedding for offline tests."""
    dims = dims or int(get_config().embeddings["dimensions"])
    out = []
    for text in texts:
        vec = np.zeros(dims, dtype=np.float32)
        tokens = [t for t in _TOKEN.findall(text.lower()) if t not in _STOP and len(t) > 1]
        for tok in tokens:
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            vec[h % dims] += 1.0
        for a, b in zip(tokens, tokens[1:]):
            h = int(hashlib.md5(f"{a}_{b}".encode()).hexdigest(), 16)
            vec[h % dims] += 0.5
        n = math.sqrt(float((vec * vec).sum())) or 1.0
        out.append((vec / n).tolist())
    return out


class Embedder:
    def __init__(self, mode: str = "live", backend: EmbedFn | None = None, replay_path: str | Path | None = None):
        self.mode = mode
        self._backend = backend
        self.recorder = Recorder(replay_path, mode) if mode in ("record", "replay") and replay_path else None
        self.calls = 0

    @property
    def backend(self) -> EmbedFn:
        if self._backend is None:
            if self.mode == "replay":
                raise ReplayMiss("replay mode has no live embedding backend")
            self._backend = GeminiBackend()
        return self._backend

    def _embed(self, texts: list[str], task: str, run_id: str | None) -> np.ndarray:
        if not texts:
            return np.zeros((0, int(get_config().embeddings["dimensions"])), dtype=np.float32)
        batch = int(get_config().embeddings["batch_size"])
        vectors: list[list[float]] = []
        start = time.monotonic()
        for i in range(0, len(texts), batch):
            part = texts[i : i + batch]
            key = Recorder.key({"task": task, "texts": part}) if self.recorder else ""
            if self.mode == "replay":
                vectors.extend(self.recorder.lookup(key))
                continue
            got = self.backend(part, task)
            self.calls += 1
            if self.mode == "record":
                self.recorder.save(key, got)
            vectors.extend(got)
        trace(run_id, "embed", "embedder", detail=f"{len(texts)} texts task={task}",
              latency_ms=int((time.monotonic() - start) * 1000))
        return normalise(np.asarray(vectors, dtype=np.float32))

    def embed_documents(self, texts: Sequence[str], run_id: str | None = None) -> np.ndarray:
        return self._embed(list(texts), "RETRIEVAL_DOCUMENT", run_id)

    def embed_query(self, text: str, run_id: str | None = None) -> np.ndarray:
        return self._embed([text], "RETRIEVAL_QUERY", run_id)[0]


_default: Embedder | None = None


def get_embedder() -> Embedder:
    global _default
    if _default is None:
        _default = Embedder()
    return _default


def set_embedder(e: Embedder | None) -> None:
    global _default
    _default = e
