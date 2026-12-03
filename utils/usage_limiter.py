"""
Sliding-window usage limits that protect the Gemini quota of a public deployment.

Each diagnostic journey makes a dozen or more Gemini calls, so the app caps
how many journeys one client can start, plus a global cap per server process
(a client can change IP or open new sessions; the global cap bounds the cost).
"""

import threading
import time
from collections import defaultdict, deque
from typing import Callable, Optional


class UsageLimiter:
    """Thread-safe: Streamlit serves each session from its own thread."""

    def __init__(
        self,
        per_client: int,
        global_limit: int,
        window_seconds: float = 3600,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.per_client = per_client
        self.global_limit = global_limit
        self.window = window_seconds
        self.clock = clock
        self._lock = threading.Lock()
        self._by_client = defaultdict(deque)
        self._all = deque()

    def try_acquire(self, client_key: str) -> Optional[float]:
        """
        Record one journey for client_key if both limits allow it.

        Returns None when allowed, otherwise the seconds until a slot frees up.
        """
        with self._lock:
            now = self.clock()
            client = self._by_client[client_key]
            self._expire(client, now)
            self._expire(self._all, now)

            waits = [
                q[0] + self.window - now
                for q, limit in ((client, self.per_client), (self._all, self.global_limit))
                if len(q) >= limit
            ]
            if waits:
                return max(waits)

            client.append(now)
            self._all.append(now)
            self._prune_idle_clients(now)
            return None

    def _prune_idle_clients(self, now: float):
        """Keep memory bounded on a long-running server"""
        if len(self._by_client) > 1000:
            for key in list(self._by_client):
                self._expire(self._by_client[key], now)
                if not self._by_client[key]:
                    del self._by_client[key]

    def _expire(self, timestamps: deque, now: float):
        while timestamps and timestamps[0] <= now - self.window:
            timestamps.popleft()
