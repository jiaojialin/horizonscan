"""The default summary recipient: one email address offered for every new topic.

Set, changed or removed on the Settings page. The topic assistant and the form start with it, so the user
need not type it each time; they can still pick another address for a topic. Each topic keeps its own
`notify` address: changing or removing the default here does not change topics already saved.
"""
from __future__ import annotations

from ..schemas import _EMAIL_RE
from ..storage import Storage, get_storage

KEY = "default_notify"


def get_default_recipient(storage: Storage | None = None) -> str | None:
    value = (storage or get_storage()).kv_get(KEY)
    return value if isinstance(value, str) and value else None


def check_address(address: str | None) -> str:
    """The address stripped, or ValueError if it is empty or does not look like an email address."""
    address = (address or "").strip()
    if not address:
        raise ValueError("enter an email address")
    if not _EMAIL_RE.match(address):
        raise ValueError(f"'{address}' does not look like an email address")
    return address


def set_default_recipient(address: str, storage: Storage | None = None) -> str:
    address = check_address(address)
    (storage or get_storage()).kv_set(KEY, address)
    return address


def clear_default_recipient(storage: Storage | None = None) -> None:
    from ..schemas import KV

    (storage or get_storage()).delete(KV, KEY)
