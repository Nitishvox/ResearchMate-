"""Store for research records.

Records are saved in a small SQLite file so history survives a restart.
Set RESEARCHMATE_DB to change the file path. MemoryStore is kept for tests
and as a fallback when the file cannot be opened.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections import OrderedDict
from contextlib import closing
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BACKEND_DIR / "data" / "research.db"
DB_PATH_ENV = "RESEARCHMATE_DB"
MAX_RECORDS = 100


class MemoryStore:
    def __init__(self, max_records: int = MAX_RECORDS) -> None:
        self._max_records = max_records
        self._items: OrderedDict[str, dict] = OrderedDict()

    def add(self, record_id: str, record: dict) -> None:
        self._items[record_id] = record
        self._items.move_to_end(record_id)
        while len(self._items) > self._max_records:
            self._items.popitem(last=False)

    def get(self, record_id: str) -> dict | None:
        return self._items.get(record_id)

    def list(self) -> list[dict]:
        """Newest first."""
        return list(reversed(self._items.values()))

    def delete(self, record_id: str) -> bool:
        return self._items.pop(record_id, None) is not None


class SQLiteStore:
    """Keep research records in a SQLite file, newest first, capped at max_records."""

    def __init__(self, path: str | Path | None = None, max_records: int = MAX_RECORDS) -> None:
        chosen = str(path) if path is not None else os.environ.get(DB_PATH_ENV, "").strip()
        self._path = Path(chosen) if chosen else DEFAULT_DB_PATH
        self._max_records = max_records
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS research (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, record_id: str, record: dict) -> None:
        payload = json.dumps(record, ensure_ascii=False)
        created_at = str(record.get("created_at", ""))
        with closing(self._connect()) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO research (id, created_at, payload) VALUES (?, ?, ?)",
                (record_id, created_at, payload),
            )
            conn.execute(
                """
                DELETE FROM research WHERE id NOT IN (
                    SELECT id FROM research
                    ORDER BY created_at DESC, rowid DESC
                    LIMIT ?
                )
                """,
                (self._max_records,),
            )
            conn.commit()

    def get(self, record_id: str) -> dict | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT payload FROM research WHERE id = ?", (record_id,)
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def list(self) -> list[dict]:
        """Newest first."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT payload FROM research ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def delete(self, record_id: str) -> bool:
        with closing(self._connect()) as conn:
            cursor = conn.execute("DELETE FROM research WHERE id = ?", (record_id,))
            conn.commit()
        return cursor.rowcount > 0


def default_store() -> MemoryStore | SQLiteStore:
    """Open the SQLite store, or fall back to memory when the file cannot be used."""
    try:
        return SQLiteStore()
    except (sqlite3.Error, OSError):
        return MemoryStore()


STORE = default_store()
