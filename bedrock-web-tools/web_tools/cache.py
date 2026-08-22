"""In-memory, self-cleaning TTL cache keyed by the original request URL.

Native WebFetch caches on the URL as the model supplied it, before the
HTTP->HTTPS upgrade, and expires entries after 15 minutes. The cache stores the
fetch result only; the summarizer still runs on every call, so a different
prompt against the same URL gets a fresh answer without a second network trip.
"""

from __future__ import annotations

import threading
import time
from typing import Any


class TTLCache:
    def __init__(self, ttl_seconds: int, max_entries: int = 256) -> None:
        self._ttl = ttl_seconds
        self._max = max_entries
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def _purge_locked(self, now: float) -> None:
        expired = [k for k, (ts, _) in self._data.items() if now - ts >= self._ttl]
        for k in expired:
            del self._data[k]
        # Bound memory even if nothing has expired yet.
        while len(self._data) > self._max:
            oldest = min(self._data, key=lambda k: self._data[k][0])
            del self._data[oldest]

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            self._purge_locked(now)
            entry = self._data.get(key)
            if entry is None:
                return None
            ts, value = entry
            if now - ts >= self._ttl:
                del self._data[key]
                return None
            return value

    def set(self, key: str, value: Any) -> None:
        now = time.monotonic()
        with self._lock:
            self._data[key] = (now, value)
            self._purge_locked(now)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            self._purge_locked(time.monotonic())
            return len(self._data)
