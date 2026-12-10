"""Extensible HMAC-signed principal authentication, scrypt password hashing, cookie+CSRF session, and RBAC."""

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import hmac
import json
import secrets
import time
from typing import Optional
import uuid
from fastapi import Depends, Header, Request

from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.revocation import get_revocation_store

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_DUMMY_SALT_B64 = base64.b64encode(b"medsupply-dummy-salt-01").decode("ascii")
_DUMMY_HASH_B64 = base64.b64encode(
    hashlib.scrypt(b"dummy-password-timing-pad", salt=b"medsupply-dummy-salt-01", n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_SCRYPT_DKLEN)
).decode("ascii")
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class UserRole(str, Enum):
    ADMIN = "admin"
    FACILITY_MANAGER = "facility_manager"
    INVENTORY_OPERATOR = "inventory_operator"
    VIEWER = "viewer"


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Verified caller identity derived strictly from signed token, never request body."""

    actor_id: str
    role: UserRole
    allowed_facility_ids: tuple[str, ...] = ()
    username: Optional[str] = None
    email: Optional[str] = None
    full_name: Optional[str] = None
    expires_at: Optional[datetime] = None
    jti: Optional[str] = None
    authenticated_via: str = "bearer"

    def can_access_facility(self, facility_id: str) -> bool:
        if self.role == UserRole.ADMIN:
            return True
        return facility_id in self.allowed_facility_ids


def hash_password(password: str) -> str:
    """Hash a plaintext password using memory-hard scrypt with random 16-byte salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${base64.b64encode(salt).decode('ascii')}${base64.b64encode(digest).decode('ascii')}"


def verify_password(password: str, encoded_hash: Optional[str]) -> bool:
    """Constant-time verification against stored scrypt hash (runs dummy scrypt when hash absent)."""
    try:
        if not encoded_hash or not encoded_hash.startswith("scrypt$"):
            salt = base64.b64decode(_DUMMY_SALT_B64.encode("ascii"))
            expected = base64.b64decode(_DUMMY_HASH_B64.encode("ascii"))
            derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_SCRYPT_DKLEN)
            hmac.compare_digest(derived, expected)
            return False
        _, n_s, r_s, p_s, salt_b64, hash_b64 = encoded_hash.split("$", 5)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(hash_b64.encode("ascii"))
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(expected),
        )
        return hmac.compare_digest(derived, expected)
    except Exception:
        return False


def create_signed_token(
    actor_id: str,
    role: UserRole,
    allowed_facility_ids: Optional[list[str]] = None,
    secret_key: Optional[str] = None,
    ttl_seconds: int = 3600,
    username: Optional[str] = None,
    email: Optional[str] = None,
    full_name: Optional[str] = None,
    jti: Optional[str] = None,
) -> str:
    """Create an HMAC-SHA256 signed token for authenticated requests and HttpOnly sessions."""
    secret = secret_key if secret_key is not None else get_settings().auth_secret_key
    if not secret:
        raise AuthenticationError("Authentication signing secret is not configured.")
    payload: dict[str, object] = {
        "sub": actor_id,
        "role": role.value,
        "facilities": list(allowed_facility_ids or []),
        "exp": int(time.time()) + ttl_seconds,
        "jti": jti or uuid.uuid4().hex,
    }
    if username:
        payload["username"] = username
    if email:
        payload["email"] = email
    if full_name:
        payload["full_name"] = full_name
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def verify_signed_token(
    token: str,
    secret_key: Optional[str] = None,
    authenticated_via: str = "bearer",
) -> AuthenticatedPrincipal:
    """Verify HMAC-SHA256 token and extract authenticated principal."""
    secret = secret_key if secret_key is not None else get_settings().auth_secret_key
    if not secret:
        raise AuthenticationError(
            "Authentication provider is not configured (AUTH_SECRET_KEY missing)."
        )
    parts = token.strip().split(".")
    if len(parts) != 2:
        raise AuthenticationError("Invalid authorization token format.")
    b64, sig = parts
    expected_sig = hmac.new(secret.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected_sig):
        raise AuthenticationError("Invalid authorization token signature.")

    padded = b64 + "=" * (-len(b64) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        exp = int(payload.get("exp", 0))
        if exp < int(time.time()):
            raise AuthenticationError("Authorization token has expired.")
        actor_id = str(payload["sub"]).strip()
        role = UserRole(payload["role"])
        facilities = tuple(str(f) for f in payload.get("facilities", []))
        jti_raw = payload.get("jti")
        jti_val = str(jti_raw).strip() if jti_raw is not None and str(jti_raw).strip() else None
        if not actor_id:
            raise ValueError("Empty actor_id")
    except AuthenticationError:
        raise
    except Exception as exc:
        raise AuthenticationError("Malformed authorization token claims.") from exc

    if jti_val and get_revocation_store().is_revoked(jti_val):
        raise AuthenticationError("Session token has been revoked.")

    return AuthenticatedPrincipal(
        actor_id=actor_id,
        role=role,
        allowed_facility_ids=facilities,
        username=payload.get("username"),
        email=payload.get("email"),
        full_name=payload.get("full_name"),
        expires_at=datetime.fromtimestamp(exp, tz=timezone.utc),
        jti=jti_val,
        authenticated_via=authenticated_via,
    )


def _enforce_active_account(principal: AuthenticatedPrincipal) -> None:
    """Reject active tokens if the persisted user account was disabled, rejected, or is pending."""
    try:
        from app.core.database import db_manager
        from app.repositories.user_repository import UserRepository

        db = db_manager.get_db()
        user_doc = UserRepository(db).find_by_id(principal.actor_id)
    except Exception:
        return
    if not user_doc:
        return
    raw_status = (user_doc.get("status") or "").strip().lower()
    if not user_doc.get("is_active", True) or raw_status in {"pending", "rejected", "disabled"}:
        raise AuthenticationError("User account is not active.")


def get_current_principal(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
) -> AuthenticatedPrincipal:
    """Extract verified principal from Bearer header OR HttpOnly session cookie (with CSRF check on writes)."""
    settings = get_settings()
    if not settings.auth_secret_key:
        raise AuthenticationError(
            "No authentication provider is configured (set AUTH_SECRET_KEY in backend/.env)."
        )

    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        principal = verify_signed_token(token, settings.auth_secret_key, authenticated_via="bearer")
        _enforce_active_account(principal)
        return principal

    cookie_token = request.cookies.get(settings.auth_cookie_name)
    if not cookie_token:
        raise AuthenticationError("Authentication required.")

    principal = verify_signed_token(cookie_token, settings.auth_secret_key, authenticated_via="cookie")
    if request.method.upper() in _MUTATING_METHODS:
        csrf_cookie = request.cookies.get(settings.auth_csrf_cookie_name) or ""
        if not csrf_cookie or not x_csrf_token or not hmac.compare_digest(csrf_cookie, x_csrf_token.strip()):
            raise AuthorizationError("Invalid or missing CSRF token.")
    _enforce_active_account(principal)
    return principal


def require_roles(*allowed_roles: UserRole):
    """Build a FastAPI dependency enforcing role membership."""

    def _checker(principal: AuthenticatedPrincipal = Depends(get_current_principal)) -> AuthenticatedPrincipal:
        if principal.role not in allowed_roles:
            raise AuthorizationError(
                f"Role '{principal.role.value}' is not authorized for this action."
            )
        return principal

    return _checker


def assert_facility_access(principal: AuthenticatedPrincipal, facility_ids: list[str], action_label: str) -> None:
    """Enforce facility-level access for non-admin principals."""
    if principal.role == UserRole.ADMIN:
        return
    unauthorized = [fid for fid in facility_ids if not principal.can_access_facility(fid)]
    if unauthorized:
        raise AuthorizationError(
            f"Principal '{principal.actor_id}' ({principal.role.value}) is not authorized to {action_label} for facility {unauthorized[0]}."
        )


def resolve_facility_scope(
    principal: AuthenticatedPrincipal,
    requested_facility_id: Optional[str] = None,
) -> Optional[set[str]]:
    """
    Resolve authorized facility IDs for read operations.
    Returns None for ADMIN without a requested_facility_id (global access),
    or a non-empty set of authorized facility IDs.
    Non-admin principals with empty facility assignments fail closed with 403.
    """
    if principal.role == UserRole.ADMIN:
        return {requested_facility_id} if requested_facility_id else None

    allowed = {fid for fid in principal.allowed_facility_ids if fid}
    if not allowed:
        raise AuthorizationError(
            f"Principal '{principal.actor_id}' ({principal.role.value}) has no assigned facilities."
        )
    if requested_facility_id:
        if requested_facility_id not in allowed:
            raise AuthorizationError(
                f"Principal '{principal.actor_id}' ({principal.role.value}) is not authorized for facility '{requested_facility_id}'."
            )
        return {requested_facility_id}
    return allowed
