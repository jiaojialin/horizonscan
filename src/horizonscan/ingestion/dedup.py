"""Duplicate removal by ID and by cosine similarity."""
from __future__ import annotations

import numpy as np

from ..config import get_config
from ..schemas import Item


def merge_by_id(items: list[Item]) -> list[Item]:
    """One item per item_id. A paper seen on several sources keeps its richest copy and all links."""
    rank = {"arxiv": 0, "semantic_scholar": 1, "openreview": 2, "huggingface": 3, "rss": 4}
    merged: dict[str, Item] = {}
    for item in items:
        cur = merged.get(item.item_id)
        if cur is None:
            merged[item.item_id] = item
            continue
        keep, other = (cur, item) if rank.get(cur.source, 9) <= rank.get(item.source, 9) else (item, cur)
        for link in other.linked_item_ids:
            if link not in keep.linked_item_ids:
                keep.linked_item_ids.append(link)
        if not keep.summary and other.summary:
            keep.summary = other.summary
        if not keep.text and other.text:
            keep.text = other.text
        for k, v in other.extra.items():
            keep.extra.setdefault(k, v)
        keep.extra.setdefault("also_on", [])
        if other.source not in keep.extra["also_on"]:
            keep.extra["also_on"].append(other.source)
        merged[item.item_id] = keep
    return list(merged.values())


def near_duplicates(new: np.ndarray, existing: np.ndarray | None = None, threshold: float | None = None) -> list[bool]:
    """For each new (normalised) vector: True when it is a near-duplicate of an existing
    vector or of an earlier new vector."""
    threshold = float(threshold if threshold is not None else get_config().dedup["chunk_cosine_threshold"])
    dup = [False] * len(new)
    kept: list[int] = []
    for i, v in enumerate(new):
        if existing is not None and len(existing):
            if float(np.max(existing @ v)) >= threshold:
                dup[i] = True
                continue
        if kept and float(np.max(new[kept] @ v)) >= threshold:
            dup[i] = True
            continue
        kept.append(i)
    return dup
