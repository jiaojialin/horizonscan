"""Leaderboard tracking: dated snapshots and a code diff for new entries and new leaders.

Each snapshot row becomes a citable section, so a claim such as "model X is now first"
cites the leaderboard and its date.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from ..config import get_config, get_secret
from ..schemas import Item
from .http import SourceError, get_json
from .sources import HarvestContext, SourceClient, parse_dt

log = logging.getLogger("horizonscan.leaderboards")

Row = dict[str, Any]


def diff_snapshots(previous: list[Row], current: list[Row], key: str = "model", category: str = "category",
                   rank: str = "rank") -> dict[str, Any]:
    """New entries per category, new leaders per category, and big rank moves."""
    prev_by_cat: dict[str, dict[str, Row]] = defaultdict(dict)
    for r in previous:
        prev_by_cat[r.get(category, "overall")][r[key]] = r
    cur_by_cat: dict[str, dict[str, Row]] = defaultdict(dict)
    for r in current:
        cur_by_cat[r.get(category, "overall")][r[key]] = r
    new_entries, new_leaders, moves = [], [], []
    for cat, rows in cur_by_cat.items():
        before = prev_by_cat.get(cat, {})
        for name, r in rows.items():
            if name not in before and before:
                new_entries.append({"category": cat, **r})
            elif name in before and r.get(rank) is not None and before[name].get(rank) is not None:
                delta = before[name][rank] - r[rank]
                if delta >= 3:
                    moves.append({"category": cat, "model": name, "from": before[name][rank], "to": r[rank]})
        leader = min(rows.values(), key=lambda x: x.get(rank) or 1e9)
        old = min(before.values(), key=lambda x: x.get(rank) or 1e9) if before else None
        if old is not None and old[key] != leader[key]:
            new_leaders.append({"category": cat, "model": leader[key], "previous": old[key]})
    return {"new_entries": new_entries, "new_leaders": new_leaders, "moves": moves}


def snapshot_sections(name: str, date: str, rows: list[Row], diff: dict[str, Any], top_n: int,
                      fmt) -> list[tuple[str, str]]:
    """One text section per category (top rows), plus a section for the diff."""
    by_cat: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        by_cat[r.get("category", "overall")].append(r)
    sections = []
    for cat, cat_rows in sorted(by_cat.items()):
        cat_rows.sort(key=lambda x: x.get("rank") or 1e9)
        lines = [f"{name} leaderboard, category '{cat}', published {date}:"]
        lines += [fmt(r) for r in cat_rows[:top_n]]
        sections.append((f"leaderboard:{cat}", "\n".join(lines)))
    changes = []
    for c in diff["new_leaders"]:
        changes.append(f"In category '{c['category']}', {c['model']} is now first on the {name} leaderboard "
                       f"published {date}, replacing {c['previous']}.")
    for c in diff["new_entries"][:30]:
        changes.append(f"New entry on the {name} leaderboard published {date}: {c['model']} "
                       f"enters category '{c['category']}' at rank {c.get('rank')}.")
    for c in diff["moves"][:20]:
        changes.append(f"On the {name} leaderboard published {date}, {c['model']} moved from rank {c['from']} "
                       f"to rank {c['to']} in category '{c['category']}'.")
    if changes:
        sections.insert(0, ("results", "\n".join(changes)))
    return sections


class ArenaClient(SourceClient):
    """Arena's official leaderboard dataset on Hugging Face (lmarena-ai/leaderboard-dataset)."""

    name = "arena"
    DATASET = "lmarena-ai/leaderboard-dataset"
    CONFIGS = ("text", "webdev", "vision")
    TOP_N = 15

    def load(self, config: str, split: str) -> list[Row]:
        from datasets import load_dataset

        token = get_secret("HF_TOKEN")
        try:
            ds = load_dataset(self.DATASET, config, split=split, token=token)
        except Exception as exc:  # noqa: BLE001 - datasets raises many error types
            raise SourceError(f"arena: {config}/{split}: {exc}") from exc
        return [dict(r) for r in ds]

    @staticmethod
    def _norm(r: Row) -> Row:
        return {"model": r.get("model_name"), "organization": r.get("organization"), "rating": r.get("rating"),
                "rank": r.get("rank"), "votes": r.get("vote_count"), "category": r.get("category") or "overall",
                "date": r.get("leaderboard_publish_date")}

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        items = []
        for config in self.CONFIGS:
            try:
                full = [self._norm(r) for r in self.load(config, "full")]
            except SourceError:
                if config == self.CONFIGS[0]:
                    raise
                continue
            dates = sorted({r["date"] for r in full if r["date"]})
            in_window = [d for d in dates if ctx.in_window(parse_dt(d))]
            if not in_window:
                continue
            latest = in_window[-1]
            before = [d for d in dates if d < in_window[0]]
            base_date = before[-1] if before else (in_window[0] if len(in_window) > 1 else None)
            current = [r for r in full if r["date"] == latest]
            previous = [r for r in full if r["date"] == base_date] if base_date and base_date != latest else []
            diff = diff_snapshots(previous, current)
            fmt = lambda r: (f"rank {int(r['rank']) if r['rank'] is not None else '?'}: {r['model']} "  # noqa: E731
                             f"({r['organization']}), rating {r['rating']:.0f}, {int(r['votes'] or 0)} votes")
            sections = snapshot_sections(f"Arena {config}", latest, current, diff, self.TOP_N, fmt)
            items.append(Item(
                item_id=f"arena:{config}@{latest}", source="arena", source_type="leaderboard",
                url=f"https://lmarena.ai/leaderboard/{config}", title=f"Arena {config} leaderboard ({latest})",
                authors=["LMArena"], published_at=parse_dt(latest),
                summary=f"Arena {config} leaderboard snapshot published {latest}, compared with {base_date or 'none'}.",
                sections=sections, run_id=ctx.run_id, feed="arena", parse_method="api",
                extra={"diff": diff, "compared_with": base_date},
            ))
        return items


class ArtificialAnalysisClient(SourceClient):
    """Artificial Analysis free Data API: benchmark indices, prices and speed per model."""

    name = "artificial_analysis"
    API = "https://artificialanalysis.ai/api/v2/data/llms/models"
    TOP_N = 25

    def harvest(self, ctx: HarvestContext) -> list[Item]:
        key = get_secret("ARTIFICIAL_ANALYSIS_API_KEY")
        if not key:
            raise SourceError("artificial_analysis: ARTIFICIAL_ANALYSIS_API_KEY is not set")
        data = get_json(self.API, headers={"x-api-key": key}, retries=2)
        models = data.get("data", data) if isinstance(data, dict) else data
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        rows = []
        for m in models or []:
            ev = m.get("evaluations") or {}
            pr = m.get("pricing") or {}
            idx = ev.get("artificial_analysis_intelligence_index")
            rows.append({
                "model": m.get("name") or m.get("slug"), "slug": m.get("slug"),
                "organization": (m.get("model_creator") or {}).get("name"),
                "release_date": m.get("release_date"), "intelligence_index": idx,
                "coding_index": ev.get("artificial_analysis_coding_index"),
                "math_index": ev.get("artificial_analysis_math_index"),
                "price_blended": pr.get("price_1m_blended_3_to_1"),
                "speed": m.get("median_output_tokens_per_second"), "category": "intelligence_index",
            })
        ranked = sorted([r for r in rows if r["intelligence_index"] is not None],
                        key=lambda r: -r["intelligence_index"])
        for i, r in enumerate(ranked, 1):
            r["rank"] = i
        # Snapshots are kept by date. Every run on the same day diffs against the latest earlier day,
        # so several profiles harvesting on one day see the same changes.
        dates = ctx.storage.kv_get("aa_snapshot_dates", []) or []
        earlier = sorted(d for d in dates if d < today)
        previous = ctx.storage.kv_get(f"aa_snapshot:{earlier[-1]}", {}) if earlier else {}
        diff = diff_snapshots((previous or {}).get("rows", []), ranked)
        if today not in dates:
            ctx.storage.kv_set(f"aa_snapshot:{today}", {"date": today, "rows": ranked})
            ctx.storage.kv_set("aa_snapshot_dates", sorted(dates + [today]))

        def fmt(r: Row) -> str:
            price = f"${r['price_blended']:.2f} per 1M tokens (blended)" if r["price_blended"] is not None else "price n/a"
            speed = f"{r['speed']:.0f} output tokens/s" if r["speed"] else "speed n/a"
            return (f"rank {r['rank']}: {r['model']} ({r['organization']}), Intelligence Index "
                    f"{r['intelligence_index']:.1f}, {price}, {speed}, released {r['release_date'] or 'n/a'}")

        sections = snapshot_sections("Artificial Analysis", today, ranked, diff, self.TOP_N, fmt)
        new_models = [r for r in ranked if ctx.in_window(parse_dt(r["release_date"]))]
        if new_models:
            sections.append(("results", "Models released in the window, per Artificial Analysis on "
                             f"{today}:\n" + "\n".join(fmt(r) for r in new_models[:30])))
        return [Item(
            item_id=f"aa:llms@{today}", source="artificial_analysis", source_type="leaderboard",
            url="https://artificialanalysis.ai/leaderboards/models", title=f"Artificial Analysis model index ({today})",
            authors=["Artificial Analysis"], published_at=parse_dt(today),
            summary=f"Artificial Analysis language model list on {today}: {len(ranked)} ranked models.",
            sections=sections, run_id=ctx.run_id, feed="artificial_analysis", parse_method="api",
            extra={"diff": diff},
        )]
