"""Abuse limits and memory housekeeping for a service that spends money per request."""

import re
import time
from collections import OrderedDict, defaultdict, deque
from typing import Deque, Dict

from fastapi import HTTPException, status


def mask_phone(number: str) -> str:
    """Keeps the country code and last four digits so logs stay useful but not personal."""
    digits = re.sub(r"\D", "", number or "")
    if len(digits) < 8:
        return "***"
    return f"+{digits[:2]}{'*' * (len(digits) - 6)}{digits[-4:]}"


class RateLimiter:
    """Sliding window per key, kept in memory (one process; use a shared store to scale out)."""

    def __init__(self, limit: int, window_seconds: float = 60.0):
        self.limit = limit
        self.window = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        hits = self._hits[key]
        while hits and now - hits[0] > self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            retry = max(1, int(self.window - (now - hits[0])) + 1)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please slow down.",
                headers={"Retry-After": str(retry)},
            )
        hits.append(now)
        if len(self._hits) > 1000:  # drop keys that have gone quiet
            for stale in [k for k, h in self._hits.items() if not h or now - h[-1] > self.window]:
                del self._hits[stale]


class ConversationStore(OrderedDict):
    """Call histories held in memory. Idle calls expire and the oldest go first when full."""

    def __init__(self, max_calls: int = 200, ttl_seconds: float = 3600.0):
        super().__init__()
        self.max_calls = max_calls
        self.ttl = ttl_seconds
        self._touched: Dict[str, float] = {}

    def touch(self, call_id: str) -> None:
        self._touched[call_id] = time.monotonic()
        self.move_to_end(call_id)

    def prune(self) -> None:
        now = time.monotonic()
        for call_id in [c for c, t in self._touched.items() if now - t > self.ttl]:
            self.pop(call_id, None)
        while len(self) > self.max_calls:
            self.popitem(last=False)
        for call_id in set(self._touched) - set(self):
            del self._touched[call_id]

    @staticmethod
    def turns(history) -> int:
        return sum(1 for m in history if m.get("role") == "user")
