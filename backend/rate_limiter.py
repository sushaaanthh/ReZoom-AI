"""
Simple thread-safe sliding-window rate limiter for Flask endpoints.
"""

from collections import defaultdict, deque
from functools import wraps
import threading
import time
from flask import jsonify, request


class SlidingWindowLimiter:
    def __init__(self):
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        now = time.time()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_requests:
                retry_after = max(1, int(q[0] + window_seconds - now))
                return False, retry_after
            q.append(now)
            return True, 0


_limiter = SlidingWindowLimiter()


def rate_limit(max_requests: int = 30, window_seconds: int = 60, scope: str = "default"):
    """Decorator enforcing per-IP/user rate limits on an endpoint."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            client_ip = request.headers.get("X-Forwarded-For", request.remote_addr or "local").split(",")[0].strip()
            bucket_key = f"{scope}:{client_ip}"
            allowed, retry_after = _limiter.check(bucket_key, max_requests, window_seconds)
            if not allowed:
                resp = jsonify(
                    {
                        "error": f"Too many requests. Please wait {retry_after}s before trying again.",
                        "code": "RATE_LIMITED",
                        "retry_after": retry_after,
                    }
                )
                resp.status_code = 429
                resp.headers["Retry-After"] = str(retry_after)
                return resp
            return fn(*args, **kwargs)

        return wrapper

    return decorator
