from collections import defaultdict, deque
from threading import Lock
from time import monotonic


class AttemptLimiter:
    """Small per-process login limiter; use a shared store before horizontal scaling."""

    def __init__(self, limit: int = 8, window_seconds: int = 900) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def is_limited(self, key: str) -> bool:
        now = monotonic()
        with self._lock:
            attempts = self._attempts[key]
            while attempts and now - attempts[0] >= self.window_seconds:
                attempts.popleft()
            return len(attempts) >= self.limit

    def record_failure(self, key: str) -> None:
        now = monotonic()
        with self._lock:
            self._attempts[key].append(now)
            if len(self._attempts) > 10_000:
                self._attempts = defaultdict(
                    deque, {item: times for item, times in self._attempts.items() if times}
                )

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)


login_limiter = AttemptLimiter()
