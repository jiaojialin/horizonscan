"""Configuration and secrets.

config.yaml holds every threshold, budget and model name. API keys and the SMTP
password live only in the local .env file (mode 600), loaded with python-dotenv.
This module is the single place that touches .env, so a hosted version can swap
it for a secret manager without changing the pipeline.
"""
from __future__ import annotations

import os
import re
import stat
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values, load_dotenv

ROOT = Path(os.environ.get("HORIZONSCAN_ROOT", Path(__file__).resolve().parents[2]))
CONFIG_PATH = Path(os.environ.get("HORIZONSCAN_CONFIG", ROOT / "config.yaml"))
ENV_PATH = Path(os.environ.get("HORIZONSCAN_ENV", ROOT / ".env"))

# Every key the system knows, with what it is used for and whether runs need it.
KEYS: list[dict[str, str]] = [
    {"name": "ANTHROPIC_API_KEY", "used_for": "All LLM roles", "need": "required"},
    {"name": "GEMINI_API_KEY", "used_for": "Embeddings", "need": "required"},
    {"name": "YOUTUBE_API_KEY", "used_for": "YouTube", "need": "source"},
    {"name": "ARTIFICIAL_ANALYSIS_API_KEY", "used_for": "Artificial Analysis", "need": "source"},
    {"name": "GITHUB_TOKEN", "used_for": "GitHub (5,000 requests an hour instead of 60)", "need": "optional"},
    {"name": "HF_TOKEN", "used_for": "Hugging Face and the Arena dataset", "need": "optional"},
    {"name": "SEMANTIC_SCHOLAR_API_KEY", "used_for": "Semantic Scholar (dedicated 1 request per second)", "need": "optional"},
]
SMTP_KEYS = ["SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"]
SECRET_NAMES = [k["name"] for k in KEYS] + ["SMTP_PASSWORD"]

# Which key a source needs before it can run (None: no key needed).
SOURCE_KEYS: dict[str, str | None] = {
    "arxiv": None,
    "semantic_scholar": None,
    "github": None,
    "openreview": None,
    "huggingface": None,
    "arena": None,
    "artificial_analysis": "ARTIFICIAL_ANALYSIS_API_KEY",
    "hackernews": None,
    "youtube": "YOUTUBE_API_KEY",
    "rss": None,
    "anthropic": None,
}
ALL_SOURCES = list(SOURCE_KEYS)


class Config(dict):
    """config.yaml as a dict with attribute access: cfg.retrieval.k."""

    def __getattr__(self, name: str) -> Any:
        try:
            value = self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc
        return Config(value) if isinstance(value, dict) else value


@lru_cache(maxsize=1)
def get_config() -> Config:
    with open(CONFIG_PATH, encoding="utf-8") as fh:
        return Config(yaml.safe_load(fh))


def reload_config() -> Config:
    get_config.cache_clear()
    return get_config()


def data_dir() -> Path:
    path = Path(os.environ.get("HORIZONSCAN_DATA", ROOT / get_config().paths["data_dir"]))
    path.mkdir(parents=True, exist_ok=True)
    return path


def profiles_dir() -> Path:
    path = Path(os.environ.get("HORIZONSCAN_PROFILES", ROOT / get_config().paths["profiles_dir"]))
    path.mkdir(parents=True, exist_ok=True)
    return path


def eval_dir() -> Path:
    return ROOT / get_config().paths["eval_dir"]


# ---------------------------------------------------------------- secrets


def load_env() -> None:
    """Load .env into the process environment (existing variables win)."""
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=False)


def get_secret(name: str) -> str | None:
    load_env()
    value = os.environ.get(name)
    return value or None


def key_status() -> list[dict[str, str]]:
    """Each key as set/missing with its last 4 characters. Never the full value."""
    load_env()
    out = []
    for key in KEYS + [{"name": n, "used_for": "Email", "need": "optional"} for n in SMTP_KEYS]:
        value = os.environ.get(key["name"], "")
        shown = ""
        if value:
            shown = f"set (…{value[-4:]})" if key["name"] in SECRET_NAMES else f"set ({value})"
        out.append({**key, "status": shown or "missing"})
    return out


_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def save_secrets(values: dict[str, str]) -> list[str]:
    """Write keys to .env only, with file mode 600. Empty values are ignored.

    Returns the names that were saved. Values are never logged.
    """
    allowed = {k["name"] for k in KEYS} | set(SMTP_KEYS)
    current: dict[str, str] = {}
    if ENV_PATH.exists():
        current = {k: v or "" for k, v in dotenv_values(ENV_PATH).items()}
    saved = []
    for name, value in values.items():
        if name not in allowed or not _ENV_NAME.match(name):
            continue
        value = (value or "").strip()
        if not value:
            continue
        if "\n" in value or "\r" in value:
            raise ValueError(f"{name}: a key cannot contain a line break")
        current[name] = value
        os.environ[name] = value
        saved.append(name)
    order = [k["name"] for k in KEYS] + SMTP_KEYS
    lines = [f"{n}={_quote(current.get(n, ''))}" for n in order]
    lines += [f"{n}={_quote(v)}" for n, v in current.items() if n not in order]
    ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(ENV_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(ENV_PATH, stat.S_IRUSR | stat.S_IWUSR)
    return saved


def _quote(value: str) -> str:
    if value and any(c in value for c in " #'\"\\$"):
        return "'" + value.replace("'", "\\'") + "'"
    return value


def missing_required_keys() -> list[str]:
    return [k["name"] for k in KEYS if k["need"] == "required" and not get_secret(k["name"])]


def source_available(source: str) -> bool:
    key = SOURCE_KEYS.get(source)
    return key is None or bool(get_secret(key))


def smtp_configured() -> bool:
    return all(get_secret(n) for n in ("SMTP_HOST", "SMTP_FROM"))


def redact(text: str) -> str:
    """Remove any known secret value from text before it is logged or shown."""
    if not text:
        return text
    load_env()
    for name in SECRET_NAMES + ["SMTP_USER"]:
        value = os.environ.get(name)
        if value and len(value) >= 6:
            text = text.replace(value, f"[{name} redacted]")
    return text
