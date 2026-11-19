"""SQLite storage behind one small interface.

Each Pydantic record in schemas.py gets a table with the same name: its primary
key, a few indexed columns used for lookups, and the full record as JSON. SQLite
runs in WAL mode so the web app reads progress while a run worker writes.

The hosted version (plan section 9) swaps this module for Cloud SQL without
changing the agents or the pipeline.
"""
from __future__ import annotations

import contextvars
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, TypeVar

from .config import data_dir
from .schemas import ALL_RECORDS, Record

T = TypeVar("T", bound=Record)

INDEXED = ["run_id", "profile_id", "status", "item_id", "kind", "created_at", "digest_id", "theme_id"]


class Storage:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else data_dir() / "horizonscan.sqlite"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._init()

    # sqlite3 connections are per thread.
    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA busy_timeout=30000")
            conn.row_factory = sqlite3.Row
            self._local.conn = conn
        return conn

    def _init(self) -> None:
        for cls in ALL_RECORDS:
            name = cls.__name__
            cols = [c for c in INDEXED if c in cls.model_fields and c != cls.pk()]
            col_sql = "".join(f", {c} TEXT" for c in cols)
            self.conn.execute(
                f"CREATE TABLE IF NOT EXISTS {name} ({cls.pk()} TEXT PRIMARY KEY{col_sql}, data TEXT NOT NULL)"
            )
            for c in cols:
                self.conn.execute(f"CREATE INDEX IF NOT EXISTS ix_{name}_{c} ON {name}({c})")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------ writes

    def put(self, record: Record) -> Record:
        cls = type(record)
        data = record.model_dump(mode="json")
        cols = [c for c in INDEXED if c in cls.model_fields and c != cls.pk()]
        names = [cls.pk(), *cols, "data"]
        values = [data[cls.pk()], *[_col(data.get(c)) for c in cols], json.dumps(data)]
        self.conn.execute(
            f"INSERT OR REPLACE INTO {cls.__name__} ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})",
            values,
        )
        return record

    def put_many(self, records: Iterable[Record]) -> None:
        records = list(records)
        if not records:
            return
        with self.transaction():
            for r in records:
                self.put(r)

    def delete(self, cls: type[Record], key: str) -> None:
        self.conn.execute(f"DELETE FROM {cls.__name__} WHERE {cls.pk()} = ?", [key])

    def delete_where(self, cls: type[Record], **where: Any) -> int:
        """Delete the records matching every condition (a list means any of its values); returns how many."""
        if not where:
            raise ValueError("delete_where needs at least one condition")
        clauses, params = self._where(cls, where)
        if clauses is None:
            return 0
        cur = self.conn.execute(f"DELETE FROM {cls.__name__} WHERE " + " AND ".join(clauses), params)
        return cur.rowcount

    # ------------------------------------------------------------ reads

    def get(self, cls: type[T], key: str) -> T | None:
        row = self.conn.execute(
            f"SELECT data FROM {cls.__name__} WHERE {cls.pk()} = ?", [key]
        ).fetchone()
        return cls.model_validate_json(row["data"]) if row else None

    def find(
        self, cls: type[T], order_by: str | None = None, desc: bool = False, limit: int | None = None, **where: Any
    ) -> list[T]:
        allowed = set(INDEXED) | {cls.pk()}
        clauses, params = self._where(cls, where)
        if clauses is None:
            return []
        sql = f"SELECT data FROM {cls.__name__}"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        if order_by:
            if order_by not in allowed:
                raise ValueError(f"cannot order by {order_by}")
            sql += f" ORDER BY {order_by} {'DESC' if desc else 'ASC'}"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [cls.model_validate_json(r["data"]) for r in self.conn.execute(sql, params)]

    @staticmethod
    def _where(cls: type[Record], where: dict[str, Any]) -> tuple[list[str] | None, list[Any]]:
        """SQL conditions for find/delete_where. (None, []) when a list condition is empty, so nothing matches."""
        allowed = set(INDEXED) | {cls.pk()}
        clauses, params = [], []
        for k, v in where.items():
            if k not in allowed:
                raise ValueError(f"{cls.__name__}.{k} is not an indexed column")
            if isinstance(v, (list, tuple, set)):
                v = list(v)
                if not v:
                    return None, []
                clauses.append(f"{k} IN ({', '.join('?' * len(v))})")
                params.extend(_col(x) for x in v)
            else:
                clauses.append(f"{k} = ?")
                params.append(_col(v))
        return clauses, params

    def all(self, cls: type[T]) -> list[T]:
        return self.find(cls)

    def count(self, cls: type[Record], **where: Any) -> int:
        clauses = [f"{k} = ?" for k in where]
        sql = f"SELECT COUNT(*) FROM {cls.__name__}" + (" WHERE " + " AND ".join(clauses) if clauses else "")
        return int(self.conn.execute(sql, [_col(v) for v in where.values()]).fetchone()[0])

    def exists(self, cls: type[Record], key: str) -> bool:
        row = self.conn.execute(f"SELECT 1 FROM {cls.__name__} WHERE {cls.pk()} = ?", [key]).fetchone()
        return row is not None

    # ------------------------------------------------------------ key-value state

    def kv_get(self, key: str, default: Any = None) -> Any:
        from .schemas import KV

        rec = self.get(KV, key)
        return rec.value if rec else default

    def kv_set(self, key: str, value: Any) -> None:
        from .schemas import KV

        self.put(KV(key=key, value=value))

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None


def _col(v: Any) -> Any:
    if v is None or isinstance(v, (str, int, float)):
        return v
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "value"):
        return v.value
    return str(v)


_default: Storage | None = None
_current: contextvars.ContextVar[Storage | None] = contextvars.ContextVar("horizonscan_storage", default=None)


def get_storage() -> Storage:
    """The storage for the current run (see use_storage), else the default database."""
    global _default
    current = _current.get()
    if current is not None:
        return current
    if _default is None:
        _default = Storage()
    return _default


@contextmanager
def use_storage(storage: Storage) -> Iterator[Storage]:
    """Route every default-storage write (traces, alerts) to this storage, e.g. an evaluation workspace."""
    token = _current.set(storage)
    try:
        yield storage
    finally:
        _current.reset(token)


def set_storage(storage: Storage | None) -> None:
    global _default
    _default = storage
