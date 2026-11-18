"""Paper parsing with section tags.

Fallback order: arXiv's HTML version (its section headings are already marked up),
then Docling on the PDF, then the abstract only. The digest says when a paper was
read from its abstract only.
"""
from __future__ import annotations

import logging
import re
import tempfile
from pathlib import Path

from bs4 import BeautifulSoup

from ..config import get_config
from ..schemas import Item
from .http import PoliteFetcher

log = logging.getLogger("horizonscan.parsing")

SECTION_MAP = [
    ("abstract", ("abstract",)),
    ("introduction", ("introduction", "motivation", "overview")),
    ("related_work", ("related work", "background", "prior work", "preliminar")),
    ("method", ("method", "approach", "model", "architecture", "framework", "design", "algorithm")),
    ("experiments", ("experiment", "setup", "evaluation", "benchmark", "implementation")),
    ("results", ("result", "finding", "analysis", "ablation", "performance", "comparison")),
    ("discussion", ("discussion", "limitation", "future work", "broader impact")),
    ("conclusion", ("conclusion", "summary")),
    ("appendix", ("appendix", "supplementary")),
    ("references", ("reference", "bibliography", "acknowledg")),
]
SKIP_SECTIONS = {"references"}


def section_label(heading: str) -> str:
    h = re.sub(r"^[\dA-Z]+(\.\d+)*\s+", "", heading.strip()).lower()
    for label, keys in SECTION_MAP:
        if any(k in h for k in keys):
            return label
    return "body"


def parse_arxiv_html(html: str) -> list[tuple[str, str]]:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "math", "nav", "footer"]):
        # Keep the alttext of math so numbers survive.
        if tag.name == "math" and tag.get("alttext"):
            tag.replace_with(f" {tag['alttext']} ")
        else:
            tag.decompose()
    sections: list[tuple[str, str]] = []
    abstract = soup.find(class_="ltx_abstract")
    if abstract:
        sections.append(("abstract", abstract.get_text(" ", strip=True).removeprefix("Abstract").strip()))
    for sec in soup.find_all("section", class_=re.compile(r"\bltx_(section|appendix)\b")):
        title_tag = sec.find(re.compile("^h[1-6]$"))
        heading = title_tag.get_text(" ", strip=True) if title_tag else ""
        label = section_label(heading)
        if "ltx_appendix" in (sec.get("class") or []):
            label = "appendix"
        if label in SKIP_SECTIONS:
            continue
        paras = [p.get_text(" ", strip=True) for p in sec.find_all(["p", "figcaption", "table"])]
        text = "\n".join(t for t in paras if t)
        if text:
            sections.append((label, f"{heading}\n{text}" if heading else text))
    return sections


def parse_markdown_sections(md: str) -> list[tuple[str, str]]:
    """Split Docling's markdown on headings and label each part."""
    sections: list[tuple[str, str]] = []
    current, buf = "body", []
    for line in md.splitlines():
        m = re.match(r"^#{1,4}\s+(.*)", line)
        if m:
            if buf:
                sections.append((current, "\n".join(buf).strip()))
            current, buf = section_label(m.group(1)), [m.group(1)]
        else:
            buf.append(line)
    if buf:
        sections.append((current, "\n".join(buf).strip()))
    return [(s, t) for s, t in sections if t and s not in SKIP_SECTIONS]


def parse_pdf_docling(pdf_bytes: bytes) -> list[tuple[str, str]]:
    from docling.document_converter import DocumentConverter

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper.pdf"
        path.write_bytes(pdf_bytes)
        doc = DocumentConverter().convert(str(path)).document
        return parse_markdown_sections(doc.export_to_markdown())


class PaperParser:
    """Parses papers in fallback order, within per-run caps."""

    def __init__(self, fetcher: PoliteFetcher, use_docling: bool = True):
        cfg = get_config().parsing
        self.fetcher = fetcher
        self.html_left = int(cfg["max_html_papers_per_run"])
        self.docling_left = int(cfg["max_docling_per_run"]) if use_docling else 0
        self.max_chars = int(cfg["max_text_chars"])

    def parse(self, item: Item) -> Item:
        already = item.parse_method in ("arxiv_html", "docling", "abstract_only")  # e.g. a snapshot item
        if item.source_type != "paper" or item.sections or already:
            if not item.parse_method:
                item.parse_method = "api"
            return item
        arxiv_id = item.item_id.split(":", 1)[1] if item.item_id.startswith("arxiv:") else None
        if arxiv_id and self.html_left > 0:
            self.html_left -= 1
            html = self.fetcher.fetch(f"https://arxiv.org/html/{arxiv_id}")
            if html:
                sections = parse_arxiv_html(html)
                if len(sections) > 1:
                    item.sections = _cap(sections, self.max_chars)
                    item.parse_method = "arxiv_html"
                    return item
        if arxiv_id and self.docling_left > 0:
            self.docling_left -= 1
            try:
                pdf = self._fetch_pdf(f"https://arxiv.org/pdf/{arxiv_id}")
                if pdf:
                    sections = parse_pdf_docling(pdf)
                    if len(sections) > 1:
                        item.sections = _cap(sections, self.max_chars)
                        item.parse_method = "docling"
                        return item
            except Exception as exc:  # noqa: BLE001 - Docling raises many error types
                log.info("docling failed for %s: %s", item.item_id, exc)
        item.sections = [("abstract", item.summary)] if item.summary else []
        item.parse_method = "abstract_only"
        return item

    def _fetch_pdf(self, url: str) -> bytes | None:
        data = self.fetcher.fetch(url, binary=True)
        return data if isinstance(data, bytes) and data[:4] == b"%PDF" else None


def _cap(sections: list[tuple[str, str]], max_chars: int) -> list[tuple[str, str]]:
    out, total = [], 0
    for s, t in sections:
        if total >= max_chars:
            break
        t = t[: max_chars - total]
        out.append((s, t))
        total += len(t)
    return out
