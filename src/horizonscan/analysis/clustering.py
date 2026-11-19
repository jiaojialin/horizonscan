"""Graph-based clustering of new items into themes, with size and growth across runs.

An edge joins two items whose embeddings have cosine similarity at or above the edge
threshold, or that are explicitly linked (a paper and its repo). Louvain community
detection (networkx, fixed seed) groups items into themes. A theme keeps the ID of a
previous-run theme when their centre embeddings are similar enough; otherwise it gets
a new ID. The largest themes get a short label from the cluster labeller (one LLM call
each). Themes feed the digest's themes section, the technology map and the ToT prompt.
"""
from __future__ import annotations

import logging
import re
import hashlib
from collections import Counter, defaultdict

import networkx as nx
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ..config import get_config
from ..embeddings import normalise
from ..llm import LLM, UNTRUSTED_RULE, BudgetExceeded, LLMError, get_llm, wrap_untrusted
from ..observability import activity
from ..observability.trace import trace
from ..retrieval.store import VectorStore, get_store
from ..schemas import Chunk, Item, Run, Theme
from ..storage import Storage, get_storage

log = logging.getLogger("horizonscan.clustering")

STOP = set("""a an the and or of for to in on with by from at as is are be via using towards toward new
large language model models llm llms based study approach paper we our its their into over under than""".split())


class ThemeLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(description="a 2 to 6 word label for what the items have in common")


def new_theme_id(profile_id: str, members: list[str]) -> str:
    """Deterministic, so a recorded evaluation replays with the same prompts."""
    return "theme_" + hashlib.sha1((profile_id + "|" + "|".join(sorted(members))).encode()).hexdigest()[:10]


def item_vectors(item_ids: list[str], profile_id: str, store: VectorStore) -> dict[str, np.ndarray]:
    """One vector per item: the mean of its chunk vectors."""
    if not item_ids:
        return {}
    out: dict[str, list[np.ndarray]] = defaultdict(list)
    for i in range(0, len(item_ids), 200):
        ids, vecs, metas = store.vectors_for(store.where(profile_id, citable_only=True, item_ids=item_ids[i:i + 200]))
        for vec, meta in zip(vecs, metas):
            out[meta["item_id"]].append(vec)
    return {k: normalise(np.mean(v, axis=0, keepdims=True))[0] for k, v in out.items()}


def build_graph(vectors: dict[str, np.ndarray], items: dict[str, Item], threshold: float) -> nx.Graph:
    g = nx.Graph()
    ids = list(vectors)
    g.add_nodes_from(ids)
    if len(ids) > 1:
        mat = np.stack([vectors[i] for i in ids])
        sims = mat @ mat.T
        for a in range(len(ids)):
            for b in range(a + 1, len(ids)):
                if sims[a, b] >= threshold:
                    g.add_edge(ids[a], ids[b], weight=float(sims[a, b]))
    for iid in ids:
        for link in items[iid].linked_item_ids if iid in items else []:
            if link in vectors and link != iid:
                w = g[iid][link]["weight"] if g.has_edge(iid, link) else 0.0
                g.add_edge(iid, link, weight=max(w, 1.0))
    return g


def fallback_label(titles: list[str]) -> str:
    words = Counter()
    for t in titles:
        for w in re.findall(r"[A-Za-z][A-Za-z0-9-]+", t):
            if w.lower() not in STOP and len(w) > 2:
                words[w] += 1
    top = [w for w, _ in words.most_common(4)]
    return " ".join(top) if top else (titles[0][:50] if titles else "Untitled theme")


def cluster(run: Run, item_ids: list[str], *, storage: Storage | None = None, store: VectorStore | None = None,
            llm: LLM | None = None, label: bool = True) -> list[Theme]:
    storage = storage or get_storage()
    store = store or get_store()
    cfg = get_config().clustering
    items = {i.item_id: i for i in storage.find(Item, item_id=item_ids)} if item_ids else {}
    vectors = item_vectors([i for i in item_ids if i in items and items[i].citable], run.profile_id, store)
    if not vectors:
        trace(run.run_id, "cluster", "clustering", detail="no items to cluster")
        return []
    act = activity.start(run.run_id, "cluster", storage, f"Grouping {len(vectors)} items into themes")
    g = build_graph(vectors, items, float(cfg["edge_threshold"]))
    communities = nx.community.louvain_communities(g, weight="weight", seed=int(cfg["seed"]))
    communities = sorted((sorted(c) for c in communities), key=lambda c: (-len(c), c[0]))

    previous = _previous_themes(run, storage)
    used_prev: set[str] = set()
    themes: list[Theme] = []
    for members in communities:
        if len(members) < int(cfg["min_theme_size"]):
            continue
        centre = normalise(np.mean([vectors[m] for m in members], axis=0, keepdims=True))[0]
        match, best = None, float(cfg["theme_match_threshold"])
        for p in previous:
            if p.theme_id in used_prev or not p.centre:
                continue
            sim = float(np.dot(centre, np.asarray(p.centre, dtype=np.float32)))
            if sim >= best:
                match, best = p, sim
        if match:
            used_prev.add(match.theme_id)
        themes.append(Theme(
            theme_id=match.theme_id if match else new_theme_id(run.profile_id, members), run_id=run.run_id,
            profile_id=run.profile_id, label=match.label if match else "", item_ids=members, size=len(members),
            growth=len(members) - (match.size if match else 0), is_new=match is None,
            centre=[round(float(x), 6) for x in centre],
        ))

    themes.sort(key=lambda t: (-t.size, -t.growth))
    n_label = int(cfg["labelled_themes"])
    for i, theme in enumerate(themes):
        titles = [items[m].title for m in theme.item_ids if m in items][:12]
        if label and i < n_label:
            act.line(f"Naming theme {i + 1} of {min(n_label, len(themes))} ({theme.size} items)")
            theme.label = label_theme(titles, run, llm) or theme.label or fallback_label(titles)
        elif not theme.label:
            theme.label = fallback_label(titles)

    storage.put_many(themes)
    for theme in themes:
        for chunk in storage.find(Chunk, item_id=theme.item_ids):
            if chunk.theme_id != theme.theme_id:
                chunk.theme_id = theme.theme_id
                storage.put(chunk)
    trace(run.run_id, "cluster", "clustering", output_ids=[t.theme_id for t in themes],
          scores={"themes": len(themes), "items": len(vectors), "edges": g.number_of_edges()},
          detail="; ".join(f"{t.label} ({t.size}, +{t.growth})" for t in themes[:10]))
    return themes


def _previous_themes(run: Run, storage: Storage) -> list[Theme]:
    from ..schemas import Run as RunRec

    runs = [r for r in storage.find(RunRec, profile_id=run.profile_id)
            if r.run_id != run.run_id and r.status in ("delivered", "held_for_review", "fallback")]
    runs.sort(key=lambda r: r.started_at, reverse=True)
    for r in runs:
        themes = storage.find(Theme, run_id=r.run_id)
        if themes:
            return themes
    return []


def label_theme(titles: list[str], run: Run, llm: LLM | None = None) -> str | None:
    llm = llm or get_llm()
    run_budget = get_config().run["label_call_budget"]
    llm.budget.set_limit(run.run_id, "labels", int(run_budget))
    try:
        res = llm.call(
            "cluster_labeler",
            "Item titles in one theme:\n" + wrap_untrusted("\n".join(f"- {t}" for t in titles), "titles"),
            system="You label clusters of research items with a short, specific label. " + UNTRUSTED_RULE,
            schema=ThemeLabel, run_id=run.run_id, stage="labels", step="cluster_label",
            max_tokens=int(get_config().llm["max_tokens_short"]),
        )
        return res.parsed.label.strip()[:80]
    except (BudgetExceeded, LLMError) as exc:
        log.info("label fallback: %s", exc)
        return None
    except Exception as exc:  # noqa: BLE001 - e.g. no API key in a dry run
        log.info("label fallback: %s", exc)
        return None
