"""In-memory sliding-window rate limiter for single-instance deployment."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from app.core.errors import RateLimitedError


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-key sliding-window rate limiter."""

    def __init__(self, window_seconds: int = 60) -> None:
        self._window = float(window_seconds)
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int) -> None:
        """Record a hit for key and raise RateLimitedError if limit is exceeded."""
        now = time.monotonic()
        cutoff = now - self._window
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= limit:
                raise RateLimitedError()
            q.append(now)
