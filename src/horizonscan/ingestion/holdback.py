"""Deterministic hold-back check for text written to steer an AI.

Flags phrases aimed at an AI ("ignore previous instructions", "you are now", role
tags), hidden text (zero-width characters, HTML comments, hidden elements) and long
base64 blocks. The pattern list lives in config.yaml. A held-back chunk is kept out
of the vector store until the user approves it on the Review page.
"""
from __future__ import annotations

import re
from functools import lru_cache

from ..config import get_config


@lru_cache(maxsize=1)
def _patterns() -> tuple[list[re.Pattern], list[str], re.Pattern]:
    cfg = get_config().holdback
    pats = [re.compile(p, re.I) for p in cfg["patterns"]]
    b64 = re.compile(r"[A-Za-z0-9+/]{%d,}={0,2}" % int(cfg["base64_min_length"]))
    return pats, list(cfg["zero_width_chars"]), b64


HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)
HIDDEN_HTML = re.compile(r"<[^>]+(display\s*:\s*none|visibility\s*:\s*hidden|\bhidden\b)[^>]*>", re.I)


def check(text: str) -> str | None:
    """Return the reason a chunk is held back, or None when it is clean."""
    pats, zero_width, b64 = _patterns()
    for p in pats:
        m = p.search(text)
        if m:
            return f"instruction-like text: '{m.group(0).strip()[:60]}'"
    for ch in zero_width:
        # Inside a word, a zero-width character hides text; between emoji (U+200D joins 👨‍💻) it is normal.
        if re.search(rf"\w{re.escape(ch)}+\w", text):
            return f"hidden zero-width character U+{ord(ch):04X} inside a word"
    min_words = int(get_config().holdback.get("comment_min_words", 12))
    for m in HTML_COMMENT.finditer(text):
        inner = m.group(0)[4:-3]
        if any(p.search(inner) for p in pats) or len(inner.split()) >= min_words:
            return "hidden HTML comment"
    if HIDDEN_HTML.search(text):
        return "hidden HTML element"
    if b64.search(text):
        return "long base64 block"
    return None
