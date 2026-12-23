"""In-memory store for research records.

Keeps the latest searches for the running server. A SQLite store will
replace it in a later step.
"""

from __future__ import annotations

from collections import OrderedDict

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


STORE = MemoryStore()
