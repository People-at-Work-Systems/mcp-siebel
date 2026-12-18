"""Per-user request rate limit: a sliding one-minute window, in memory.

In memory means per process: the harness runs as one uvicorn worker (a PoC
reference — documented), so a restart forgets the counters, which is fine for
a limit whose job is to stop a runaway client, not to meter usage.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from collections.abc import Callable

WINDOW_SECONDS = 60.0


class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._per_minute = per_minute
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, user: str) -> bool:
        """Count one request for ``user``; False when the window is full.
        Refused requests are counted too, so hammering does not get cheaper."""
        now = self._clock()
        hits = self._hits[user]
        while hits and now - hits[0] >= WINDOW_SECONDS:
            hits.popleft()
        allowed = len(hits) < self._per_minute
        hits.append(now)
        if len(hits) > 4 * self._per_minute:  # bound memory under a flood
            hits.popleft()
        return allowed
