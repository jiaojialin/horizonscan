"""Recursive chunking: about 500 tokens per chunk with 100 tokens of overlap."""
from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter

from ..config import get_config
from ..schemas import Chunk, Item


def splitter() -> RecursiveCharacterTextSplitter:
    cfg = get_config().chunking
    cpt = int(cfg["chars_per_token"])
    return RecursiveCharacterTextSplitter(
        chunk_size=int(cfg["chunk_tokens"]) * cpt,
        chunk_overlap=int(cfg["overlap_tokens"]) * cpt,
        separators=["\n\n", "\n", ". ", " ", ""],
    )


def item_sections(item: Item) -> list[tuple[str, str]]:
    if item.sections:
        return item.sections
    parts = []
    if item.summary:
        parts.append(("abstract" if item.source_type == "paper" else "summary", item.summary))
    if item.text:
        parts.append(("body", item.text))
    return parts


def chunk_item(item: Item, run_id: str | None = None) -> list[Chunk]:
    sp = splitter()
    chunks: list[Chunk] = []
    for section, text in item_sections(item):
        label = "leaderboard" if section.startswith("leaderboard:") else section
        for piece in sp.split_text(text or ""):
            piece = piece.strip()
            if len(piece) < 40:
                continue
            chunks.append(Chunk(
                chunk_id=f"{item.item_id}#{len(chunks)}", item_id=item.item_id, text=piece, section=label,
                source=item.source, source_type=item.source_type, published_at=item.published_at,
                run_id=run_id, feed=item.feed, title=item.title, url=item.url,
            ))
    return chunks


def embed_text(chunk: Chunk) -> str:
    """Text sent to the embedder: title and section give each chunk its context."""
    return f"{chunk.title}\n[{chunk.section}]\n{chunk.text}"
