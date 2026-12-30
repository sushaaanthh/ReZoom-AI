"""
Shared rate limiting for ReZoom AI.

Uses Upstash Redis REST when configured, so limits are consistent across
Vercel serverless instances. A process-local fallback keeps local development
working until the Upstash environment variables are configured.
"""
from collections import defaultdict, deque
from functools import wraps
import hashlib
import json
import logging
import os
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import g, jsonify, request

logger = logging.getLogger("rezoom.rate_limit")

_UPSTASH_URL = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
_UPSTASH_TOKEN = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
_REQUIRE_REDIS = os.getenv("RATE_LIMIT_REQUIRE_REDIS", "false").lower() == "true"
_REDIS_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
local ttl = redis.call('TTL', KEYS[1])
return {count, ttl}
"""


class SlidingWindowLimiter:
    """Thread-safe local fallback. Production should use the shared Redis store."""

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
                return False, max(1, int(q[0] + window_seconds - now))
            q.append(now)
            return True, max(1, int(window_seconds))


_local_limiter = SlidingWindowLimiter()
_warned_local_fallback = False


def _redis_check(key: str, window_seconds: int) -> tuple[int, int]:
    """Atomically increment a fixed-window counter using the Upstash REST API."""
    endpoint = f"{_UPSTASH_URL}/"
    command = ["EVAL", _REDIS_SCRIPT, "1", key, str(window_seconds)]
    req = Request(
        endpoint,
        data=json.dumps(command).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {_UPSTASH_TOKEN}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(req, timeout=2.5) as response:
        payload = json.loads(response.read().decode("utf-8"))
    result = payload.get("result")
    if not isinstance(result, list) or len(result) < 2:
        raise RuntimeError("Unexpected Upstash rate-limit response")
    return int(result[0]), max(1, int(result[1]))


def _check(key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
    global _warned_local_fallback
    if _UPSTASH_URL and _UPSTASH_TOKEN:
        try:
            count, retry_after = _redis_check(key, window_seconds)
            return count <= max_requests, retry_after
        except (HTTPError, URLError, TimeoutError, ValueError, RuntimeError, OSError) as exc:
            logger.error("Upstash rate-limit check failed (%s)", type(exc).__name__)
            if _REQUIRE_REDIS:
                raise

    elif _REQUIRE_REDIS:
        raise RuntimeError("Upstash rate limiting is required but its environment variables are missing")

    if not _warned_local_fallback:
        logger.warning(
            "Upstash is not configured or unavailable; using process-local rate limits. "
            "Set UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN for shared limits."
        )
        _warned_local_fallback = True
    return _local_limiter.check(key, max_requests, window_seconds)


def _client_ip() -> str:
    # Vercel supplies x-real-ip from its edge. Do not trust arbitrary forwarded chains.
    return (request.headers.get("X-Real-IP") or request.remote_addr or "unknown").strip()[:100]


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:32]


def _rate_limited_response(retry_after: int, message: str = "Too many requests. Please wait before trying again."):
    response = jsonify({
        "error": message,
        "code": "RATE_LIMITED",
        "retry_after": retry_after,
    })
    response.status_code = 429
    response.headers["Retry-After"] = str(retry_after)
    return response


def rate_limit(
    max_requests: int = 30,
    window_seconds: int = 60,
    scope: str = "default",
    daily_limit: int | None = None,
    daily_scope: str | None = None,
    identity_field: str | None = None,
):
    """Limit by IP and, when authenticated, user ID; optionally enforce a shared daily user quota."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            identities = [f"ip:{_fingerprint(_client_ip())}"]
            user = getattr(g, "current_user", None)
            user_id = str(user.get("id", "")) if isinstance(user, dict) else ""
            if user_id:
                identities.append(f"user:{_fingerprint(user_id)}")

            if identity_field:
                body = request.get_json(silent=True)
                value = body.get(identity_field) if isinstance(body, dict) else None
                if isinstance(value, str) and value.strip():
                    identities.append(f"identity:{_fingerprint(value.strip().lower())}")

            try:
                for identity in identities:
                    allowed, retry_after = _check(
                        f"rezoom:rl:{scope}:{identity}", max_requests, window_seconds
                    )
                    if not allowed:
                        return _rate_limited_response(retry_after)

                if daily_limit and user_id:
                    bucket = daily_scope or scope
                    allowed, retry_after = _check(
                        f"rezoom:quota:{bucket}:{_fingerprint(user_id)}",
                        daily_limit,
                        86400,
                    )
                    if not allowed:
                        return _rate_limited_response(
                            retry_after,
                            "Your daily usage limit has been reached. Please try again later.",
                        )
            except Exception:
                logger.exception("Rate-limit storage unavailable")
                response = jsonify({
                    "error": "Request protection is temporarily unavailable. Please try again shortly.",
                    "code": "RATE_LIMIT_UNAVAILABLE",
                })
                response.status_code = 503
                response.headers["Retry-After"] = "30"
                return response

            return fn(*args, **kwargs)

        return wrapper
    return decorator
