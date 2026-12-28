"""Per-user request rate limiting for the GMP endpoints (engineering protection, not a clinical rule).

Plan generation, replacement assessment / options and confirmation each run whole-plan validations, so they are
limited per authenticated user (Firebase uid) and per bucket with a sliding window.

Configuration: DMS_GMP_RATE_LIMITS = "generate=10/60,assess=30/60,confirm=10/60"  (requests / seconds; a missing
bucket uses the default below; "off" disables all limits, e.g. for load tests). The defaults are ENGINEERING values
chosen to stop abuse without affecting normal use; the project lead confirms them before production.

Limitation (documented in DEPLOYMENT.md): the counter is in process memory. With several server instances each
instance limits independently; a shared limiter (e.g. at the gateway) is needed for a strict global limit.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque

DEFAULTS = {"generate": (10, 60.0), "assess": (30, 60.0), "confirm": (10, 60.0)}
ENV = "DMS_GMP_RATE_LIMITS"


class RateLimited(Exception):
    def __init__(self, retry_after: float):
        super().__init__("rate limited")
        self.retry_after = retry_after


def parse(raw: str | None) -> dict[str, tuple[int, float]] | None:
    """None = limits off. Invalid entries raise ValueError (fail at start-up, never silently unlimited)."""
    if raw is not None and raw.strip().lower() == "off":
        return None
    limits = dict(DEFAULTS)
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        name, _, spec = part.partition("=")
        count, _, window = spec.partition("/")
        if name.strip() not in DEFAULTS or not count.strip().isdigit() or int(count) < 1:
            raise ValueError(f"{ENV}: bad entry {part!r}")
        w = float(window)
        if not 0 < w <= 3600:
            raise ValueError(f"{ENV}: window must be in (0, 3600] seconds")
        limits[name.strip()] = (int(count), w)
    return limits


class SlidingWindowLimiter:
    def __init__(self, limits: dict[str, tuple[int, float]] | None, clock=time.monotonic):
        self.limits = limits
        self.clock = clock
        self._hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, uid: str, bucket: str) -> None:
        if self.limits is None:
            return
        count, window = self.limits[bucket]
        now = self.clock()
        with self._lock:
            q = self._hits[(uid, bucket)]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= count:
                raise RateLimited(retry_after=max(0.0, q[0] + window - now))
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


_limiter: SlidingWindowLimiter | None = None


def limiter() -> SlidingWindowLimiter:
    global _limiter
    if _limiter is None:
        _limiter = SlidingWindowLimiter(parse(os.environ.get(ENV)))
    return _limiter
