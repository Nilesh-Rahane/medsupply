"""Configurable rate limiting abstraction supporting in-memory and Redis backends."""

from __future__ import annotations

from collections import defaultdict, deque
import hashlib
import logging
import math
import threading
import time
from typing import Any, Optional, Protocol
from fastapi import Request

from app.core.config import get_settings
from app.core.exceptions import RateLimitError, ServiceUnavailableError

logger = logging.getLogger(__name__)

_REDIS_SLIDING_WINDOW_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], tonumber(ARGV[2]))
end
local ttl = redis.call("TTL", KEYS[1])
if ttl < 0 then
    ttl = tonumber(ARGV[2])
    redis.call("EXPIRE", KEYS[1], ttl)
end
if current > tonumber(ARGV[1]) then
    return {0, ttl}
end
return {1, ttl}
"""


class RateLimiterBackend(Protocol):
    """Protocol for rate limiter backends."""

    def check(self, policy: str, key: str, max_requests: int, window_seconds: int) -> None:
        """Consume one unit for (policy, key) or raise RateLimitError / ServiceUnavailableError."""

    def reset(self) -> None:
        """Clear in-memory state for tests."""


class MemoryRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter for local dev and isolated tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(self, policy: str, key: str, max_requests: int, window_seconds: int) -> None:
        if max_requests <= 0 or window_seconds <= 0:
            return
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket_key = f"{policy}:{key}"
        with self._lock:
            bucket = self._buckets[bucket_key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= max_requests:
                retry_after = max(1, int(math.ceil(window_seconds - (now - bucket[0]))))
                raise RateLimitError(
                    message=f"Rate limit exceeded for {policy}. Please retry in {retry_after}s.",
                    retry_after_seconds=retry_after,
                    details={"policy": policy, "retry_after_seconds": retry_after},
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


class RedisRateLimiter:
    """Distributed fixed/sliding-window rate limiter backed by atomic Redis operations."""

    def __init__(
        self,
        redis_url: str,
        *,
        fail_closed: bool = True,
        client: Optional[Any] = None,
        fallback: Optional[MemoryRateLimiter] = None,
    ) -> None:
        self.redis_url = redis_url
        self.fail_closed = fail_closed
        self._client = client
        self._fallback = fallback or MemoryRateLimiter()
        self._lock = threading.Lock()

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        with self._lock:
            if self._client is not None:
                return self._client
            try:
                import redis  # type: ignore[import-not-found]
            except ImportError as exc:
                raise RuntimeError("redis package is not installed") from exc
            self._client = redis.Redis.from_url(
                self.redis_url,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
                decode_responses=True,
            )
            return self._client

    @staticmethod
    def _namespaced_key(policy: str, key: str) -> str:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        return f"medsupply:rl:{policy}:{digest}"

    def check(self, policy: str, key: str, max_requests: int, window_seconds: int) -> None:
        if max_requests <= 0 or window_seconds <= 0:
            return
        namespaced = self._namespaced_key(policy, key)
        try:
            client = self._get_client()
            result = client.eval(
                _REDIS_SLIDING_WINDOW_LUA,
                1,
                namespaced,
                max_requests,
                window_seconds,
            )
            allowed = int(result[0])
            ttl = max(1, int(result[1])) if len(result) > 1 else window_seconds
        except RateLimitError:
            raise
        except Exception as exc:
            if self.fail_closed:
                logger.error("Redis rate limiter unavailable in fail-closed mode for policy=%s: %s", policy, type(exc).__name__)
                raise ServiceUnavailableError(
                    message="Rate limiting backend is temporarily unavailable.",
                    code="RATE_LIMITER_UNAVAILABLE",
                ) from exc
            logger.warning("Redis rate limiter unavailable (%s); falling back to memory limiter.", type(exc).__name__)
            self._fallback.check(policy, key, max_requests, window_seconds)
            return

        if allowed == 0:
            raise RateLimitError(
                message=f"Rate limit exceeded for {policy}. Please retry in {ttl}s.",
                retry_after_seconds=ttl,
                details={"policy": policy, "retry_after_seconds": ttl},
            )

    def reset(self) -> None:
        self._fallback.reset()


_LIMITER_LOCK = threading.Lock()
_CACHED_LIMITER: Optional[RateLimiterBackend] = None
_CACHED_LIMITER_SIG: Optional[tuple[str, str, bool]] = None


def get_rate_limiter() -> RateLimiterBackend:
    """Return configured rate limiter backend (memory or redis)."""
    global _CACHED_LIMITER, _CACHED_LIMITER_SIG
    settings = get_settings()
    backend = (getattr(settings, "rate_limit_backend", "memory") or "memory").strip().lower()
    redis_url = (getattr(settings, "redis_url", "") or "").strip()
    is_prod = (settings.app_env or "").strip().lower() == "production"
    sig = (backend, redis_url, is_prod)

    with _LIMITER_LOCK:
        if _CACHED_LIMITER is not None and _CACHED_LIMITER_SIG == sig:
            return _CACHED_LIMITER
        if backend == "redis":
            _CACHED_LIMITER = RedisRateLimiter(
                redis_url=redis_url,
                fail_closed=is_prod,
            )
        else:
            _CACHED_LIMITER = MemoryRateLimiter()
        _CACHED_LIMITER_SIG = sig
        return _CACHED_LIMITER


def reset_rate_limiter_cache() -> None:
    """Reset cached rate limiter state (intended for tests)."""
    global _CACHED_LIMITER, _CACHED_LIMITER_SIG
    with _LIMITER_LOCK:
        if _CACHED_LIMITER is not None:
            _CACHED_LIMITER.reset()
        _CACHED_LIMITER = None
        _CACHED_LIMITER_SIG = None


def get_policy_limits(policy: str) -> tuple[int, int]:
    """Return (max_requests, window_seconds) for a named rate-limit policy."""
    settings = get_settings()
    policies: dict[str, tuple[int, int]] = {
        "auth_login": (
            int(getattr(settings, "auth_login_rate_limit", 5)),
            int(getattr(settings, "auth_login_rate_window_seconds", 60)),
        ),
        "auth_signup": (
            int(getattr(settings, "auth_signup_rate_limit", 5)),
            int(getattr(settings, "auth_signup_rate_window_seconds", 60)),
        ),
        "ai_assistant": (
            int(getattr(settings, "ai_rate_limit_requests", 20)),
            int(getattr(settings, "ai_rate_limit_window_seconds", 60)),
        ),
        "procurement_plan": (
            int(getattr(settings, "procurement_plan_rate_limit", 10)),
            int(getattr(settings, "generation_rate_limit_window_seconds", 60)),
        ),
        "prediction_run": (
            int(getattr(settings, "prediction_run_rate_limit", 10)),
            int(getattr(settings, "generation_rate_limit_window_seconds", 60)),
        ),
        "redistribution_optimize": (
            int(getattr(settings, "redistribution_optimize_rate_limit", 10)),
            int(getattr(settings, "generation_rate_limit_window_seconds", 60)),
        ),
    }
    return policies.get(policy, (30, 60))


def check_rate_limit(policy: str, key: str) -> None:
    """Enforce configured rate limit for the given policy and caller key."""
    max_requests, window_seconds = get_policy_limits(policy)
    get_rate_limiter().check(policy, key, max_requests, window_seconds)


def extract_client_ip(request: Optional[Request]) -> str:
    """Safely extract client IP address from FastAPI Request without trusting arbitrary headers."""
    if request is not None and request.client and request.client.host:
        return str(request.client.host).strip() or "unknown"
    return "unknown"
