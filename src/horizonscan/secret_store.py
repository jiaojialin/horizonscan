"""Where API keys and email settings live: the OS keychain, or a private file as the fallback.

Both live outside the project folder, so keys survive a new version, a re-download or a re-install,
and never travel with a zipped copy of the project.

  keychain  macOS Keychain, Windows Credential Manager, or the Linux Secret Service (GNOME Keyring,
            KWallet) through the `keyring` library. Encrypted at rest, unlocked at login.
  file      ~/.config/horizonscan/secrets.env (%APPDATA%\\horizonscan on Windows), mode 600. Used where no
            keychain is available (headless Linux, a locked keychain over SSH) or when chosen explicitly.

HORIZONSCAN_SECRET_STORE=auto|keychain|file picks the store (default auto: the keychain when one works).
Reads check the keychain first, then the file, so a value saved by the fallback is always found.
"""
from __future__ import annotations

import logging
import os
import stat
import sys
from pathlib import Path

from dotenv import dotenv_values

log = logging.getLogger("horizonscan.secrets")

SERVICE = "horizonscan"


def store_dir() -> Path:
    if os.environ.get("HORIZONSCAN_SECRETS_DIR"):
        return Path(os.environ["HORIZONSCAN_SECRETS_DIR"])
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", Path.home())) / "horizonscan"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "horizonscan"


def _quote(value: str) -> str:
    if value and any(c in value for c in " #'\"\\$"):
        return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return value


class FileStore:
    def __init__(self, path: Path | None = None):
        self.path = path or store_dir() / "secrets.env"

    @property
    def label(self) -> str:
        perms = "Windows account permissions" if sys.platform == "win32" else "readable only by you (mode 600)"
        return f"private file {self.path} ({perms}, not encrypted)"

    def all(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        return {k: v for k, v in dotenv_values(self.path).items() if v}

    def get(self, name: str) -> str | None:
        return self.all().get(name)

    def set_many(self, values: dict[str, str]) -> None:
        current = self.all()
        current.update(values)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            os.chmod(self.path.parent, stat.S_IRWXU)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("# HorizonScan keys. Written by the Settings page; keep this file private.\n")
            fh.writelines(f"{k}={_quote(v)}\n" for k, v in sorted(current.items()))
        if sys.platform != "win32":
            os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)


class KeychainStore:
    def __init__(self, backend):
        self.backend = backend

    @property
    def label(self) -> str:
        mod = type(self.backend).__module__
        if "macOS" in mod:
            return "macOS Keychain (encrypted)"
        if "Windows" in mod:
            return "Windows Credential Manager (encrypted)"
        if "SecretService" in mod or "libsecret" in mod.lower():
            return "Linux Secret Service keyring (encrypted)"
        if "kwallet" in mod.lower():
            return "KWallet (encrypted)"
        return f"system keyring ({type(self.backend).__name__})"

    def get(self, name: str) -> str | None:
        return self.backend.get_password(SERVICE, name) or None

    def set_many(self, values: dict[str, str]) -> None:
        for k, v in values.items():
            self.backend.set_password(SERVICE, k, v)


def _usable_keychain() -> KeychainStore | None:
    """The system keyring, if one is installed, real (not the fail/null/plaintext backends) and readable."""
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return None
    try:
        backend = keyring.get_keyring()
    except Exception:  # noqa: BLE001 - a broken keyring config means no keychain
        return None
    name = f"{type(backend).__module__}.{type(backend).__name__}".lower()
    if isinstance(backend, fail.Keyring) or "null" in name or "plaintext" in name or "keyrings.alt" in name:
        return None
    if getattr(backend, "priority", 1) <= 0:
        return None
    try:
        backend.get_password(SERVICE, "__probe__")  # a read; fails when the keychain is locked or unreachable
    except Exception as exc:  # noqa: BLE001 - e.g. KeyringLocked, D-Bus not running
        log.info("keychain not usable, using the private file: %s", type(exc).__name__)
        return None
    return KeychainStore(backend)


class SecretStore:
    """The keychain when one works, with the private file as the fallback for reads and failed writes."""

    def __init__(self, mode: str | None = None):
        self.mode = (mode or os.environ.get("HORIZONSCAN_SECRET_STORE", "auto")).lower()
        self.file = FileStore()
        self.keychain = None if self.mode == "file" else _usable_keychain()
        if self.mode == "keychain" and self.keychain is None:
            log.warning("HORIZONSCAN_SECRET_STORE=keychain but no keychain is usable; using the private file")

    @property
    def label(self) -> str:
        return self.keychain.label if self.keychain else self.file.label

    def get(self, name: str) -> str | None:
        if self.keychain:
            try:
                value = self.keychain.get(name)
                if value:
                    return value
            except Exception as exc:  # noqa: BLE001
                log.info("keychain read failed for %s: %s", name, type(exc).__name__)
        return self.file.get(name)

    def save(self, values: dict[str, str]) -> str:
        """Save values; returns the label of the store they went to."""
        if not values:
            return self.label
        if self.keychain:
            try:
                self.keychain.set_many(values)
                return self.keychain.label
            except Exception as exc:  # noqa: BLE001 - a locked keychain falls back to the file
                log.warning("keychain write failed (%s); saving to the private file", type(exc).__name__)
        self.file.set_many(values)
        return self.file.label
