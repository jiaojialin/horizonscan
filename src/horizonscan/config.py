"""Configuration and secrets.

config.yaml holds every threshold, budget and model name. API keys and email settings live in the
OS keychain, or a private mode-600 file outside the project folder (secret_store.py), so they survive
new versions and re-installs. This module is the single place that reads and writes them, so a hosted
version can swap in a secret manager without changing the pipeline. Environment variables still win,
for CI and tests.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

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


_migrated = False


def _ensure_migrated() -> None:
    """Copy data and profiles from the project folder (older versions) to the app folder, once."""
    global _migrated
    if _migrated:
        return
    _migrated = True
    if os.environ.get("HORIZONSCAN_DATA") or os.environ.get("HORIZONSCAN_PROFILES"):
        return  # explicit locations: the caller decides what lives there
    from .locations import default_data_dir, default_profiles_dir, migrate_legacy

    migrate_legacy(ROOT, default_data_dir(), default_profiles_dir())


def data_dir() -> Path:
    """Run data (SQLite, vector index, digests, logs). Outside the project folder; see locations.py."""
    from .locations import default_data_dir

    _ensure_migrated()
    path = Path(os.environ.get("HORIZONSCAN_DATA") or default_data_dir())
    path.mkdir(parents=True, exist_ok=True)
    return path


def profiles_dir() -> Path:
    """Topic profiles, one YAML file each. Outside the project folder; see locations.py."""
    from .locations import default_profiles_dir

    _ensure_migrated()
    path = Path(os.environ.get("HORIZONSCAN_PROFILES") or default_profiles_dir())
    path.mkdir(parents=True, exist_ok=True)
    return path


def eval_dir() -> Path:
    return ROOT / get_config().paths["eval_dir"]


# ---------------------------------------------------------------- secrets


ALL_SETTING_NAMES = [k["name"] for k in KEYS] + SMTP_KEYS
_loaded = False
_store = None


def secret_store():
    from .secret_store import SecretStore

    global _store
    if _store is None:
        _store = SecretStore()
    return _store


def reset_secrets() -> None:
    """Forget the loaded store (tests, or after changing HORIZONSCAN_SECRET_STORE)."""
    global _loaded, _store
    _loaded, _store = False, None


def _migrate_legacy_env() -> list[str]:
    """Move keys from an old project-folder .env into the store, then blank them there."""
    if not ENV_PATH.exists():
        return []
    values = {k: v for k, v in dotenv_values(ENV_PATH).items() if v and k in ALL_SETTING_NAMES}
    if not values:
        return []
    where = secret_store().save(values)
    fd = os.open(ENV_PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(f"# HorizonScan moved these keys to: {where}\n# Manage them on the Settings page.\n")
        fh.writelines(f"{n}=\n" for n in ALL_SETTING_NAMES)
    return sorted(values)


def load_env() -> None:
    """Load keys from the store into the process environment once (existing variables win)."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    _migrate_legacy_env()
    store = secret_store()
    for name in ALL_SETTING_NAMES:
        if not os.environ.get(name):
            value = store.get(name)
            if value:
                os.environ[name] = value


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


def store_label() -> str:
    return secret_store().label


_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def save_secrets(values: dict[str, str]) -> list[str]:
    """Save keys to the keychain (or the private file). Empty values are ignored.

    Returns the names that were saved. Values are never logged.
    """
    load_env()
    clean: dict[str, str] = {}
    for name, value in values.items():
        if name not in ALL_SETTING_NAMES or not _ENV_NAME.match(name):
            continue
        value = (value or "").strip()
        if not value:
            continue
        if "\n" in value or "\r" in value:
            raise ValueError(f"{name}: a key cannot contain a line break")
        clean[name] = value
    if clean:
        secret_store().save(clean)
        os.environ.update(clean)
    return list(clean)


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
