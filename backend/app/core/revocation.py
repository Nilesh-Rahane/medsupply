"""Shared session token revocation store supporting MongoDB and Redis backends."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Optional, Protocol

from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)


class TokenRevocationStore(Protocol):
    """Protocol for checking and recording revoked JWT/HMAC session JTIs."""

    def revoke(self, jti: str, expires_at: Optional[datetime] = None) -> None:
        """Persist a revoked token identifier until its natural expiration."""

    def is_revoked(self, jti: str) -> bool:
        """Return True if the token identifier has been revoked."""


class MemoryTokenRevocationStore:
    """Process-local fallback revocation store used only in non-production unit tests without DB."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._revoked: dict[str, float] = {}

    def revoke(self, jti: str, expires_at: Optional[datetime] = None) -> None:
        if not jti:
            return
        exp_ts = expires_at.timestamp() if expires_at is not None else time.time() + 3600
        with self._lock:
            self._revoked[jti] = exp_ts

    def is_revoked(self, jti: str) -> bool:
        if not jti:
            return False
        now = time.time()
        with self._lock:
            exp_ts = self._revoked.get(jti)
            if exp_ts is None:
                return False
            if exp_ts < now:
                self._revoked.pop(jti, None)
                return False
            return True

    def reset(self) -> None:
        with self._lock:
            self._revoked.clear()


_DEV_MEMORY_REVOCATION = MemoryTokenRevocationStore()


class MongoTokenRevocationStore:
    """Shared MongoDB-backed revocation store using the `revoked_tokens` collection."""

    collection_name = "revoked_tokens"

    def __init__(self, fail_closed: bool = False) -> None:
        self.fail_closed = fail_closed

    def _get_db(self) -> Any:
        from app.core.database import db_manager

        if getattr(db_manager, "_db", None) is not None:
            return db_manager.get_db()
        try:
            # Support monkeypatched db_manager.get_db in isolated TestClient fixtures
            return db_manager.get_db()
        except Exception:
            return None

    def revoke(self, jti: str, expires_at: Optional[datetime] = None) -> None:
        if not jti:
            return
        db = self._get_db()
        if db is None:
            if self.fail_closed:
                raise ServiceUnavailableError(
                    message="Session revocation store is unavailable.",
                    code="REVOCATION_STORE_UNAVAILABLE",
                )
            _DEV_MEMORY_REVOCATION.revoke(jti, expires_at=expires_at)
            return
        now = datetime.now(timezone.utc)
        doc = {
            "jti": jti,
            "revoked_at": now,
            "expires_at": expires_at or now,
        }
        db[self.collection_name].find_one_and_update(
            {"jti": jti},
            {"$set": doc},
            upsert=True,
        )

    def is_revoked(self, jti: str) -> bool:
        if not jti:
            return False
        db = self._get_db()
        if db is None:
            if self.fail_closed:
                raise ServiceUnavailableError(
                    message="Session revocation store is unavailable.",
                    code="REVOCATION_STORE_UNAVAILABLE",
                )
            return _DEV_MEMORY_REVOCATION.is_revoked(jti)
        return db[self.collection_name].find_one({"jti": jti}) is not None


class RedisTokenRevocationStore:
    """Shared Redis-backed revocation store using SETEX with token TTL."""

    def __init__(
        self,
        redis_url: str,
        *,
        fail_closed: bool = True,
        client: Optional[Any] = None,
    ) -> None:
        self.redis_url = redis_url
        self.fail_closed = fail_closed
        self._client = client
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
    def _key(jti: str) -> str:
        return f"medsupply:revoked:{jti}"

    def revoke(self, jti: str, expires_at: Optional[datetime] = None) -> None:
        if not jti:
            return
        ttl = 3600
        if expires_at is not None:
            ttl = max(1, int((expires_at - datetime.now(timezone.utc)).total_seconds()))
        try:
            self._get_client().setex(self._key(jti), ttl, "1")
        except Exception as exc:
            if self.fail_closed:
                logger.error("Redis revocation store unavailable on revoke: %s", type(exc).__name__)
                raise ServiceUnavailableError(
                    message="Session revocation store is temporarily unavailable.",
                    code="REVOCATION_STORE_UNAVAILABLE",
                ) from exc
            logger.warning("Redis revocation store unavailable (%s); using dev fallback.", type(exc).__name__)
            _DEV_MEMORY_REVOCATION.revoke(jti, expires_at=expires_at)

    def is_revoked(self, jti: str) -> bool:
        if not jti:
            return False
        try:
            return bool(self._get_client().exists(self._key(jti)))
        except Exception as exc:
            if self.fail_closed:
                logger.error("Redis revocation store unavailable on check: %s", type(exc).__name__)
                raise ServiceUnavailableError(
                    message="Session revocation store is temporarily unavailable.",
                    code="REVOCATION_STORE_UNAVAILABLE",
                ) from exc
            logger.warning("Redis revocation store unavailable (%s); using dev fallback.", type(exc).__name__)
            return _DEV_MEMORY_REVOCATION.is_revoked(jti)


def get_revocation_store() -> TokenRevocationStore:
    """Return configured shared revocation store (MongoDB by default, or Redis)."""
    settings = get_settings()
    backend = (getattr(settings, "revocation_backend", "mongo") or "mongo").strip().lower()
    is_prod = settings.is_production
    if backend == "redis":
        return RedisTokenRevocationStore(
            redis_url=(getattr(settings, "redis_url", "") or "").strip(),
            fail_closed=is_prod,
        )
    return MongoTokenRevocationStore(fail_closed=is_prod)


def reset_dev_revocation_store() -> None:
    """Clear process-local fallback revocation entries (tests only)."""
    _DEV_MEMORY_REVOCATION.reset()
