"""ChromaDB access: one collection, cosine distance, topic/date/section/source type as metadata.

Only the ingestion worker writes (add, tag_topic). Everyone else reads.
A chunk can belong to several topics; each topic is a boolean metadata key
(topic_<profile-id>), so one collection serves every profile.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np

from ..config import data_dir, get_config
from ..schemas import Chunk

log = logging.getLogger("horizonscan.store")


def topic_key(profile_id: str) -> str:
    return "topic_" + profile_id.replace("-", "_")


def _ts(dt) -> int:
    return int(dt.timestamp()) if dt is not None else 0


class VectorStore:
    def __init__(self, path: str | Path | None = None):
        import chromadb
        from chromadb.config import Settings

        cfg = get_config().store
        self.path = Path(path) if path else data_dir() / "chroma"
        self.client = chromadb.PersistentClient(path=str(self.path), settings=Settings(anonymized_telemetry=False))
        self.col = self.client.get_or_create_collection(
            cfg["collection"], metadata={"hnsw:space": cfg["distance"]}
        )

    def close(self) -> None:
        """Stop the client's database threads (about 13 per client in chromadb 1.5). Safe to call twice."""
        self.client.close()

    # ------------------------------------------------------------ writes (worker only)

    def add(self, chunks: list[Chunk], vectors: np.ndarray, profile_id: str, citable: dict[str, bool]) -> None:
        if not chunks:
            return
        metas = []
        for c in chunks:
            metas.append({
                "item_id": c.item_id, "source": c.source, "source_type": c.source_type, "section": c.section,
                "published_ts": _ts(c.published_at), "title": c.title[:300], "url": c.url[:500],
                "feed": c.feed or "", "citable": bool(citable.get(c.item_id, True)), topic_key(profile_id): True,
            })
        for i in range(0, len(chunks), 500):
            sl = slice(i, i + 500)
            self.col.upsert(
                ids=[c.chunk_id for c in chunks[sl]], embeddings=vectors[sl].tolist(),
                documents=[c.text for c in chunks[sl]], metadatas=metas[sl],
            )

    def tag_topic(self, chunk_ids: list[str], profile_id: str) -> None:
        """Add a topic flag to chunks another profile already stored."""
        if not chunk_ids:
            return
        got = self.col.get(ids=chunk_ids, include=["metadatas"])
        metas = []
        for m in got["metadatas"]:
            m = dict(m)
            m[topic_key(profile_id)] = True
            metas.append(m)
        self.col.update(ids=got["ids"], metadatas=metas)

    # ------------------------------------------------------------ reads

    def where(self, profile_id: str, since_ts: int | None = None, until_ts: int | None = None,
              citable_only: bool = True, item_ids: list[str] | None = None) -> dict[str, Any]:
        clauses: list[dict[str, Any]] = [{topic_key(profile_id): True}]
        if since_ts:
            clauses.append({"published_ts": {"$gte": int(since_ts)}})
        if until_ts:
            clauses.append({"published_ts": {"$lte": int(until_ts)}})
        if citable_only:
            clauses.append({"citable": True})
        if item_ids:
            clauses.append({"item_id": {"$in": list(item_ids)}})
        return clauses[0] if len(clauses) == 1 else {"$and": clauses}

    def query(self, vector: np.ndarray, n: int, where: dict[str, Any]) -> list[dict[str, Any]]:
        """Top n chunks by cosine similarity, with their embeddings."""
        total = self.col.count()
        if total == 0:
            return []
        res = self.col.query(
            query_embeddings=[np.asarray(vector).tolist()], n_results=min(n, total), where=where,
            include=["documents", "metadatas", "distances", "embeddings"],
        )
        out = []
        for i, cid in enumerate(res["ids"][0]):
            out.append({
                "chunk_id": cid, "text": res["documents"][0][i], "meta": res["metadatas"][0][i],
                "similarity": 1.0 - float(res["distances"][0][i]),
                "embedding": np.asarray(res["embeddings"][0][i], dtype=np.float32),
            })
        return out

    def get(self, chunk_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not chunk_ids:
            return {}
        res = self.col.get(ids=list(chunk_ids), include=["documents", "metadatas", "embeddings"])
        return {
            cid: {"chunk_id": cid, "text": res["documents"][i], "meta": res["metadatas"][i],
                  "embedding": np.asarray(res["embeddings"][i], dtype=np.float32)}
            for i, cid in enumerate(res["ids"])
        }

    def existing_ids(self, chunk_ids: list[str]) -> set[str]:
        if not chunk_ids:
            return set()
        return set(self.col.get(ids=list(chunk_ids), include=[])["ids"])

    def vectors_for(self, where: dict[str, Any], limit: int = 5000) -> tuple[list[str], np.ndarray, list[dict]]:
        res = self.col.get(where=where, include=["embeddings", "metadatas"], limit=limit)
        vecs = np.asarray(res["embeddings"], dtype=np.float32) if len(res["ids"]) else np.zeros((0, 1))
        return list(res["ids"]), vecs, list(res["metadatas"])

    def count(self) -> int:
        return self.col.count()


_default: VectorStore | None = None


def get_store() -> VectorStore:
    global _default
    if _default is None:
        _default = VectorStore()
    return _default


def set_store(store: VectorStore | None) -> None:
    global _default
    _default = store
