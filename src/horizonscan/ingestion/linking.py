"""Cross-source links: a paper, its GitHub repo, its forum discussion and related videos.

Discussion threads and videos are attention signals. They are linked to items and
shown as links, but digest claims are never grounded in them.
"""
from __future__ import annotations

import re
from collections import defaultdict

from ..schemas import Item

GITHUB_URL = re.compile(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
ARXIV_REF = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})|arXiv:\s?(\d{4}\.\d{4,5})", re.I)
HF_URL = re.compile(r"huggingface\.co/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def _refs(item: Item) -> set[str]:
    text = " ".join([item.url, item.summary, item.text[:20000]] + [s for _, s in item.sections][:3])
    text += " " + str(item.extra.get("story_url") or "") + " " + str(item.extra.get("github_repo") or "")
    refs = set()
    for m in GITHUB_URL.finditer(text):
        repo = m.group(1).lower().removesuffix(".git").rstrip(".")
        refs.add(f"github:{repo}")
    for m in ARXIV_REF.finditer(text):
        refs.add(f"arxiv:{m.group(1) or m.group(2)}")
    for m in HF_URL.finditer(text):
        name = m.group(1).lower()
        if not name.startswith(("datasets/", "spaces/", "papers/", "blog/")):
            refs.add(f"hf:{name}")
    refs.discard(item.item_id)
    return refs


def link_items(items: list[Item]) -> int:
    """Add linked_item_ids in place, in both directions. Returns the number of new links."""
    by_id = {i.item_id: i for i in items}
    titles = {_norm_title(i.title): i.item_id for i in items if i.source_type == "paper" and len(i.title) > 20}
    links: dict[str, set[str]] = defaultdict(set)
    for item in items:
        for ref in _refs(item):
            if ref in by_id:
                links[item.item_id].add(ref)
                links[ref].add(item.item_id)
        # A thread or video whose title contains a paper title links to that paper.
        if item.source_type in ("discussion", "video", "news", "announcement"):
            low = _norm_title(item.title + " " + item.summary[:500])
            for t, pid in titles.items():
                if t and t in low:
                    links[item.item_id].add(pid)
                    links[pid].add(item.item_id)
    added = 0
    for iid, refs in links.items():
        item = by_id[iid]
        for r in sorted(refs):
            if r not in item.linked_item_ids:
                item.linked_item_ids.append(r)
                added += 1
    return added
