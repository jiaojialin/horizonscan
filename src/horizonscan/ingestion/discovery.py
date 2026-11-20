"""Query expansion and citation-network hops when results are sparse."""
from __future__ import annotations

import logging

from ..config import get_config
from ..schemas import Item, SourceQuery
from .http import SourceError, report
from .sources import HarvestContext, SemanticScholarClient, SourceClient

log = logging.getLogger("horizonscan.discovery")


def expanded_terms(ctx: HarvestContext, source: str) -> list[str]:
    """Terms for a second attempt: the plan's confirmed expansions, then the profile's include terms."""
    q = ctx.query(source)
    expansions = [t.strip() for t in q.qualifiers.get("expansions", "").split(",") if t.strip()]
    pool = expansions + list(ctx.profile.include)
    for other in ctx.plan.queries:
        pool += other.terms
    seen = {t.lower() for t in q.terms}
    out = []
    for t in pool:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:6]


def harvest_with_expansion(client: SourceClient, ctx: HarvestContext) -> tuple[list[Item], bool]:
    """Harvest once; if the source returns fewer than sparse_threshold items, retry with expanded terms."""
    items = client.harvest(ctx)
    threshold = int(get_config().ingestion["sparse_threshold"])
    if len(items) >= threshold or client.name in ("arena", "artificial_analysis", "anthropic", "rss"):
        return items, False
    terms = expanded_terms(ctx, client.name)
    if not terms:
        return items, False
    report(f"only {len(items)} found; searching again with wider terms")
    q = ctx.query(client.name)
    original = ctx.plan.queries
    ctx.plan.queries = [x for x in original if x.source != client.name] + [
        SourceQuery(source=client.name, terms=terms, qualifiers=q.qualifiers)
    ]
    try:
        more = client.harvest(ctx)
    except SourceError as exc:
        log.info("expansion failed for %s: %s", client.name, exc)
        more = []
    finally:
        ctx.plan.queries = original
    known = {i.item_id for i in items}
    return items + [i for i in more if i.item_id not in known], True


def citation_hops(seeds: list[Item], ctx: HarvestContext, s2: SemanticScholarClient | None = None) -> list[Item]:
    """Papers inside the window that cite the seed papers (one hop on Semantic Scholar)."""
    cfg = get_config().ingestion
    s2 = s2 or SemanticScholarClient()
    limit = int(cfg["max_hop_items"])
    out: dict[str, Item] = {}
    for seed in seeds[:5]:
        sid = seed.extra.get("s2_id")
        if not sid and seed.item_id.startswith("arxiv:"):
            sid = "arXiv:" + seed.item_id.split(":", 1)[1]
        if not sid:
            continue
        try:
            citing = s2.citing_papers(sid, limit=20)
        except SourceError as exc:
            log.info("citation hop failed for %s: %s", seed.item_id, exc)
            continue
        for p in citing:
            if not p.get("paperId"):
                continue
            item = SemanticScholarClient.to_item(p, ctx.run_id)
            if item and ctx.in_window(item.published_at) and not ctx.excluded(item.title + item.summary):
                item.feed = "semantic-scholar-citations"
                item.linked_item_ids.append(seed.item_id)
                out.setdefault(item.item_id, item)
            if len(out) >= limit:
                return list(out.values())
    return list(out.values())
