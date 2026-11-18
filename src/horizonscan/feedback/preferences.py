"""User feedback: relevance ratings, noise flags and preference weights.

Each "relevant" raises the weight of the item's feed and theme by one step; each
"not relevant" or "noise" lowers them by one step. Weights stay within fixed bounds,
so feedback reorders results but never hides a source. Retrieval multiplies each
chunk's similarity by its weights when it ranks chunks; the relevance gate still
uses the raw similarity. Feedback never edits a profile or deletes data by itself.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from ..config import get_config
from ..schemas import Feedback, PreferenceWeight
from ..storage import Storage, get_storage


def weight_id(profile_id: str, kind: str, key: str) -> str:
    return f"{profile_id}|{kind}|{key}"


def record(run_id: str, profile_id: str, target_id: str, rating: str, *, source_feed: str | None,
           theme_id: str | None, note: str | None = None, storage: Storage | None = None) -> Feedback:
    storage = storage or get_storage()
    fb = Feedback(run_id=run_id, profile_id=profile_id, target_id=target_id, rating=rating, note=note or None,
                  source_feed=source_feed, theme_id=theme_id)
    storage.put(fb)
    return fb


def weights(profile_id: str, storage: Storage | None = None) -> dict[tuple[str, str], float]:
    storage = storage or get_storage()
    return {(w.kind, w.key): w.weight for w in storage.find(PreferenceWeight, profile_id=profile_id)}


def apply_pending(profile_id: str, run_id: str | None = None, storage: Storage | None = None) -> list[dict]:
    """Before a run: fold unapplied feedback into the weights. Returns the changes for the run report."""
    storage = storage or get_storage()
    cfg = get_config().feedback
    step, lo, hi = float(cfg["step"]), float(cfg["min_weight"]), float(cfg["max_weight"])
    current = {(w.kind, w.key): w for w in storage.find(PreferenceWeight, profile_id=profile_id)}
    before = {k: w.weight for k, w in current.items()}
    pending = [f for f in storage.find(Feedback, profile_id=profile_id) if not f.applied]
    for fb in pending:
        delta = step if fb.rating == "relevant" else -step
        for kind, key in (("feed", fb.source_feed), ("theme", fb.theme_id)):
            if not key:
                continue
            w = current.get((kind, key)) or PreferenceWeight(
                weight_id=weight_id(profile_id, kind, key), profile_id=profile_id, kind=kind, key=key,
                weight=float(cfg["initial_weight"]))
            w.weight = round(min(hi, max(lo, w.weight + delta)), 4)
            w.updated_at = datetime.now(timezone.utc)
            current[(kind, key)] = w
        fb.applied = True
    storage.put_many(list(current.values()) + pending)
    changes = []
    for k, w in current.items():
        old = before.get(k, float(cfg["initial_weight"]))
        if abs(old - w.weight) > 1e-9:
            changes.append({"kind": k[0], "key": k[1], "from": old, "to": w.weight})
    return changes


def feed_removal_suggestions(profile_id: str, storage: Storage | None = None) -> list[str]:
    """Feeds with at least N noise flags. Removing one is a profile change the user confirms."""
    storage = storage or get_storage()
    n = int(get_config().feedback["feed_removal_noise_flags"])
    counts = Counter(f.source_feed for f in storage.find(Feedback, profile_id=profile_id)
                     if f.rating == "noise" and f.source_feed)
    return [feed for feed, c in counts.items() if c >= n]


def ranking_multiplier(w: dict[tuple[str, str], float], feed: str | None, theme_id: str | None) -> float:
    return w.get(("feed", feed or ""), 1.0) * w.get(("theme", theme_id or ""), 1.0)
