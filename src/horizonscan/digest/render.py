"""Digest renderer: executive summary, themes section, bullet updates with source links,
and a technology map. Saved as Markdown next to the run report."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import data_dir
from ..schemas import Claim, Digest, DigestTheme, Item, Profile, Run, TechEntry, Theme
from ..storage import Storage


def digest_dir(profile_id: str, run: Run) -> Path:
    d = data_dir() / "digests" / profile_id / f"{run.started_at:%Y-%m-%d}-{run.run_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


class Citations:
    """Numbers each cited chunk once, in order of first use."""

    def __init__(self, chunks: dict[str, dict[str, Any]]):
        self.chunks = chunks
        self.order: list[str] = []

    def ref(self, chunk_ids: list[str]) -> str:
        marks = []
        for cid in chunk_ids:
            if cid not in self.order:
                self.order.append(cid)
            n = self.order.index(cid) + 1
            url = self.chunks.get(cid, {}).get("meta", {}).get("url", "")
            if cid not in self.chunks and cid.startswith("http"):
                url = cid
            marks.append(f"[[{n}]]({url})" if url else f"[{n}: {cid}]")
        return " ".join(marks)


def build_digest(*, run: Run, profile: Profile, status: str, themes: list[Theme], checked: dict[str, Any] | None,
                 chunks: dict[str, dict[str, Any]], dropped_themes: list[str], failed_sources: list[str],
                 notes: list[str], storage: Storage, fallback: list[dict] | None = None,
                 report_claims: list[Claim] | None = None) -> Digest:
    digest = Digest(run_id=run.run_id, profile_id=profile.id, status=status,
                    themes=[DigestTheme(theme_id=t.theme_id, label=t.label, size=t.size, growth=t.growth,
                                        is_new=t.is_new) for t in themes],
                    dropped_themes=dropped_themes, failed_sources=failed_sources, notes=notes,
                    unverified=fallback is not None, fallback_items=fallback or [])
    claims: list[Claim] = []
    if checked:
        by_text = {c.text: c for c in report_claims or []}
        for c in checked.get("executive_summary", []) + checked.get("bullets", []):
            claim = c if isinstance(c, Claim) else by_text.get(c["text"]) or Claim(text=c["text"], chunk_ids=c["chunk_ids"])
            claim.digest_id = digest.digest_id
            claims.append(claim)
        item_of = {cid: chunks[cid]["meta"]["item_id"] for cid in chunks}
        digest.technology_map = [
            TechEntry(name=t["name"], kind=t.get("kind", "other"),
                      item_ids=sorted({item_of[c] for c in t["chunk_ids"] if c in item_of}))
            for t in checked.get("technology_map", [])
        ]
        digest.theme_summaries = {t["theme_id"]: t["summary"] for t in checked.get("themes", [])}
        summary_claims = [c for c in claims if c.theme_id is None]
        digest.summary = " ".join(c.text for c in summary_claims)
        digest.claim_ids = [c.claim_id for c in claims]
    storage.put_many(claims)
    out = digest_dir(profile.id, run)
    md = render_markdown(digest, profile, run, claims, chunks, checked, storage)
    path = out / "digest.md"
    path.write_text(md, encoding="utf-8")
    digest.markdown_path = str(path)
    digest.report_path = str(out / "report.html")
    storage.put(digest)
    return digest


STATUS_TITLE = {
    "delivered": "Digest",
    "held_for_review": "Digest (held for review)",
    "fallback": "Unverified fallback summary",
    "no_new_findings": "No new findings",
    "failed": "Run failed",
}


def render_markdown(digest: Digest, profile: Profile, run: Run, claims: list[Claim],
                    chunks: dict[str, dict[str, Any]], checked: dict[str, Any] | None, storage: Storage) -> str:
    cite = Citations(chunks)
    window = ""
    if run.window_start and run.window_end:
        window = f"{run.window_start:%Y-%m-%d} to {run.window_end:%Y-%m-%d}"
    lines = [f"# {STATUS_TITLE.get(digest.status, 'Digest')}: {profile.name}", "",
             f"Run {run.run_id} · window {window} · generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", ""]

    if digest.failed_sources:
        lines += [f"> **Sources that failed or were skipped:** {', '.join(digest.failed_sources)}", ""]

    if digest.status == "fallback":
        lines += ["> **Unverified.** No draft passed the checks, so this summary lists the top items with no "
                  "synthesized claims.", ""]
        for it in digest.fallback_items:
            lines += [f"- **[{it['title']}]({it['url']})** ({it['source']}, {it['published']})",
                      f"  {it['abstract'][:400]}", ""]
    elif digest.status == "no_new_findings":
        lines += ["No new items passed the checks in this window.", ""]
    elif checked:
        lines += ["## Executive summary", ""]
        for c in [c for c in claims if c.theme_id is None]:
            lines.append(f"{c.text} {cite.ref(c.chunk_ids)}")
        lines += ["", "## Themes", ""]
        theme_summaries = digest.theme_summaries or {t["theme_id"]: t["summary"] for t in checked.get("themes", [])}
        for t in digest.themes:
            growth = "new theme" if t.is_new else f"{t.growth:+d} since the previous run"
            lines.append(f"- **{t.label}**: {t.size} items, {growth}. {theme_summaries.get(t.theme_id, '')}")
        lines += ["", "## Updates", ""]
        for t in digest.themes:
            bullets = [c for c in claims if c.theme_id == t.theme_id]
            if not bullets:
                continue
            lines += [f"### {t.label}", ""]
            for c in bullets:
                flag = " *(single source: verify)*" if c.new_best_claim else ""
                lines.append(f"- {c.text} {cite.ref(c.chunk_ids)}{flag}")
            lines.append("")
        known = {t.theme_id for t in digest.themes}
        other = [c for c in claims if c.theme_id is not None and c.theme_id not in known]
        if other:
            lines += ["### Other updates", ""]
            lines += [f"- {c.text} {cite.ref(c.chunk_ids)}" for c in other]
            lines.append("")
        if digest.technology_map:
            items = {i.item_id: i for i in storage.find(Item, item_id=[x for t in digest.technology_map for x in t.item_ids])}
            lines += ["## Technology map", "", "| Name | Kind | Mentioned in |", "|---|---|---|"]
            for t in digest.technology_map:
                refs = ", ".join(f"[{items[i].title[:60]}]({items[i].url})" for i in t.item_ids if i in items)
                lines.append(f"| {t.name} | {t.kind} | {refs} |")
            lines.append("")
    if digest.dropped_themes:
        lines += [f"> Themes dropped because no evidence passed the relevance gate: {', '.join(digest.dropped_themes)}", ""]
    for note in digest.notes:
        lines.append(f"> {note}")
    if digest.notes:
        lines.append("")
    if cite.order:
        lines += ["## Sources", ""]
        for i, cid in enumerate(cite.order, 1):
            if cid not in chunks:
                lines.append(f"{i}. `{cid}` (not a retrieved chunk)")
                continue
            m = chunks[cid]["meta"]
            lines.append(f"{i}. [{m.get('title', '')}]({m.get('url', '')}) · {m.get('source')} · "
                         f"{m.get('section')} · `{cid}`")
        lines.append("")
    return "\n".join(lines)
