"""Fallback summary: titles, links and abstracts of the top items, no synthesized claims,
labelled "unverified". Sent when no draft passes the checks."""
from __future__ import annotations

from ..config import get_config
from ..schemas import Item
from ..storage import Storage


def fallback_items(item_ids: list[str], storage: Storage, themes=None) -> list[dict]:
    n = int(get_config().run["fallback_top_items"])
    order = []
    for t in sorted(themes or [], key=lambda t: (-t.size, -t.growth)):
        order += [i for i in t.item_ids if i not in order]
    order += [i for i in item_ids if i not in order]
    items = {i.item_id: i for i in storage.find(Item, item_id=order[: n * 3])} if order else {}
    out = []
    for iid in order:
        it = items.get(iid)
        if it is None or not it.citable:
            continue
        out.append({"item_id": it.item_id, "title": it.title, "url": it.url, "source": it.source,
                    "published": it.published_at.date().isoformat() if it.published_at else "",
                    "abstract": (it.summary or it.text)[:600]})
        if len(out) >= n:
            break
    return out
