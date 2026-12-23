"""Caps how often this server calls a free public service, whatever its visitors do."""

from __future__ import annotations

import threading
import time


class TokenBucket:
    """Allows `capacity` calls at once, then one more every `refill_s` seconds."""

    def __init__(self, capacity: int, refill_s: float) -> None:
        self._capacity = capacity
        self._refill_s = refill_s
        self._tokens = float(capacity)
        self._updated = time.monotonic()
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            now = time.monotonic()
            gained = (now - self._updated) / self._refill_s
            self._tokens = min(self._capacity, self._tokens + gained)
            self._updated = now
            if self._tokens < 1:
                return False
            self._tokens -= 1
            return True
