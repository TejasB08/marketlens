from collections import OrderedDict
from collections.abc import Callable
from threading import Lock
from time import monotonic
from typing import Any


class SimpleCache:
    """A bounded, process-local LRU cache with a fixed TTL per write."""

    def __init__(
        self, ttl_seconds: int = 300, max_entries: int = 512, *,
        clock: Callable[[], float] = monotonic,
    ):
        if max_entries < 1:
            raise ValueError("Cache capacity must be positive.")
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._clock = clock
        self._lock = Lock()
        self._entries: OrderedDict[str, Any] = OrderedDict()
        # A fixed TTL makes insertion order also expiration order. Reads affect only LRU order.
        self._deadlines: OrderedDict[str, float] = OrderedDict()

    def _expire(self, now: float) -> None:
        while self._deadlines:
            key = next(iter(self._deadlines))
            if self._deadlines[key] > now:
                break
            del self._deadlines[key]
            del self._entries[key]

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            self._expire(self._clock())
            if key not in self._entries:
                return default
            self._entries.move_to_end(key)
            return self._entries[key]

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            now = self._clock()
            self._expire(now)
            if key in self._entries:
                del self._deadlines[key]
            elif len(self._entries) == self._max_entries:
                oldest, _ = self._entries.popitem(last=False)
                del self._deadlines[oldest]
            self._entries[key] = value
            self._entries.move_to_end(key)
            self._deadlines[key] = now + self._ttl


stock_cache = SimpleCache(ttl_seconds=300, max_entries=512)
