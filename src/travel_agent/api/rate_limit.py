"""In-memory, per-client rate limit for trip generation.

A client identified by ``X-Client-ID`` may start a fixed number of trip
generations within a rolling window. The limit is shared by the REST
(``POST /trips``) and SSE (``POST /trips/stream``) endpoints, and an attempt is
recorded only once the request is about to run the workflow, so a request that
is rejected as busy never consumes quota while a failed generation still counts.

The store is process-local and resets on restart. This is intentional for the
current single-instance Render deployment: no Redis or other external service is
required. A ``threading.Lock`` guards the check-and-record critical section so
concurrent requests cannot over-admit, and clients with no attempt left inside
the window are reclaimed, so the store stays bounded by the number of clients
active within the window rather than growing for the process lifetime.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Hashable
from dataclasses import dataclass

# Maximum generation attempts per client within the rolling window.
GENERATION_LIMIT = 5
# Rolling window length in seconds (one hour).
GENERATION_WINDOW_SECONDS = 60 * 60

RATE_LIMIT_DETAIL = "Too many trip generation attempts. Please try again later."


@dataclass(frozen=True)
class RateLimitDecision:
    """Outcome of a rate-limit check for a single client.

    ``retry_after`` is the number of whole seconds until the next attempt is
    allowed, and is ``0`` when the attempt was allowed.
    """

    allowed: bool
    retry_after: int


class RateLimiter:
    """Fixed-attempt rolling-window limiter keyed by an opaque client id.

    Entries are kept in least-recently-used order so clients whose every attempt
    has left the window can be reclaimed from the front of the store.
    """

    def __init__(
        self,
        *,
        limit: int = GENERATION_LIMIT,
        window_seconds: float = GENERATION_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        self._attempts: OrderedDict[Hashable, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key: Hashable) -> RateLimitDecision:
        """Record one attempt for ``key`` and report whether it is allowed.

        Attempts older than the window are pruned first. When fewer than
        ``limit`` attempts remain within the window the new attempt is recorded
        and allowed; otherwise it is rejected with the seconds remaining until
        the oldest recorded attempt leaves the window.
        """
        with self._lock:
            now = self._clock()
            cutoff = now - self._window
            attempts = self._attempts.get(key)
            if attempts is None:
                attempts = deque()
                self._attempts[key] = attempts
            else:
                while attempts and attempts[0] <= cutoff:
                    attempts.popleft()
                self._attempts.move_to_end(key)
            if len(attempts) >= self._limit:
                decision = RateLimitDecision(
                    allowed=False,
                    retry_after=max(1, math.ceil(attempts[0] + self._window - now)),
                )
            else:
                attempts.append(now)
                decision = RateLimitDecision(allowed=True, retry_after=0)
            self._prune_idle(cutoff)
            return decision

    def _prune_idle(self, cutoff: float) -> None:
        """Drop clients whose most recent attempt has left the window.

        The store is in least-recently-used order, so every fully-expired client
        sits before the first still-active one; stop at that first active entry.
        Keeps memory bounded by the number of clients active within the window.
        """
        while self._attempts:
            attempts = next(iter(self._attempts.values()))
            if attempts and attempts[-1] > cutoff:
                break
            self._attempts.popitem(last=False)


# Process-wide limiter shared by both generation endpoints.
generation_limiter = RateLimiter()


def check_generation_limit(client_id: Hashable) -> RateLimitDecision:
    """Record and check one generation attempt for ``client_id``.

    Resolves the shared limiter at call time so tests can substitute an isolated
    instance without rebinding this function.
    """
    return generation_limiter.check(client_id)
