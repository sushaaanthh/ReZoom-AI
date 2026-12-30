"""
Shared rate limiting for ReZoom AI.

Production counters are stored in the existing Supabase PostgreSQL database,
so limits are shared across Vercel serverless instances. Local development
without DATABASE_URL uses a process-local sliding-window fallback.
"""
from collections import defaultdict, deque
from functools import wraps
import hashlib
import logging
import os
import threading
import time

from flask import g, jsonify, request

from db import db_session

logger = logging.getLogger("rezoom.rate_limit")
_DATABASE_CONFIGURED = bool(os.getenv("DATABASE_URL", "").strip())
_cleanup_lock = threading.Lock()
_cleanup_counter = 0


class SlidingWindowLimiter:
    """Thread-safe local fallback for development without a database."""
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


def _database_check(key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
    """Atomically increment a fixed-window bucket in Supabase Postgres."""
    global _cleanup_counter
    now = int(time.time())
    window_start = (now // window_seconds) * window_seconds
    bucket_key = f"{key}:{window_start}"
    retry_after = max(1, window_start + window_seconds - now)

    with db_session() as conn:
        row = conn.execute(
            """
            INSERT INTO rate_limit_buckets (bucket_key, hit_count, expires_at)
            VALUES (?, 1, to_timestamp(?))
            ON CONFLICT (bucket_key)
            DO UPDATE SET hit_count = rate_limit_buckets.hit_count + 1
            RETURNING hit_count
            """,
            (bucket_key, window_start + (window_seconds * 2)),
        ).fetchone()
        count = int(row["hit_count"])

    # Keep the small counter table bounded without a scheduled job.
    with _cleanup_lock:
        _cleanup_counter += 1
        should_cleanup = _cleanup_counter >= 1000
        if should_cleanup:
            _cleanup_counter = 0
    if should_cleanup:
        try:
            with db_session() as conn:
                conn.execute("DELETE FROM rate_limit_buckets WHERE expires_at < NOW()")
                conn.execute("DELETE FROM auth_sessions WHERE expires_at < NOW() OR revoked_at < NOW() - INTERVAL '7 days'")
                conn.execute("DELETE FROM password_resets WHERE expires_at::timestamptz < NOW() - INTERVAL '7 days' OR (used_at IS NOT NULL AND used_at::timestamptz < NOW() - INTERVAL '7 days')")
        except Exception as exc:
            logger.warning("Rate-limit bucket cleanup failed (%s)", type(exc).__name__)

    return count <= max_requests, retry_after


def _check(key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
    global _warned_local_fallback
    if _DATABASE_CONFIGURED:
        # Never silently fall back to per-instance limits in production if
        # Supabase is configured but unavailable: fail closed instead.
        return _database_check(key, max_requests, window_seconds)

    if not _warned_local_fallback:
        logger.warning(
            "DATABASE_URL is not configured; using process-local rate limits. "
            "Production must configure DATABASE_URL for shared rate limiting."
        )
        _warned_local_fallback = True
    return _local_limiter.check(key, max_requests, window_seconds)


def _client_ip() -> str:
    # Vercel supplies x-real-ip. Do not trust arbitrary forwarded chains.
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
    """Limit by IP and authenticated user; optionally enforce a daily user quota."""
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
                        logger.warning(
                            "Request rate limit exceeded",
                            extra={"event": "rate_limit_exceeded", "scope": scope, "status_code": 429},
                        )
                        return _rate_limited_response(retry_after)

                if daily_limit:
                    bucket = daily_scope or scope
                    quota_identities = {f"ip:{_fingerprint(_client_ip())}"}
                    if user_id:
                        quota_identities.add(f"user:{_fingerprint(user_id)}")
                    for quota_identity in quota_identities:
                        allowed, retry_after = _check(
                            f"rezoom:quota:{bucket}:{quota_identity}",
                            daily_limit,
                            86400,
                        )
                        if not allowed:
                            logger.warning(
                                "Daily AI quota exceeded",
                                extra={"event": "daily_quota_exceeded", "scope": bucket, "status_code": 429},
                            )
                            return _rate_limited_response(
                                retry_after,
                                "Your daily usage limit has been reached. Please try again later.",
                            )
            except Exception:
                logger.exception("Supabase rate-limit storage unavailable")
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
