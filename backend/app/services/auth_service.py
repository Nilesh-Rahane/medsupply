"""Authentication and session business service using UserRepository and HMAC-SHA256 tokens."""

from datetime import datetime, timedelta, timezone
import logging
import secrets
from pymongo.database import Database

from app.core.auth import (
    AuthenticatedPrincipal,
    UserRole,
    create_signed_token,
    hash_password,
    verify_password,
)
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError, ConflictError
from app.models.user import LoginRequest, SessionUserResponse, UserCreate
from app.repositories.user_repository import UserRepository

logger = logging.getLogger(__name__)


class AuthService:
    """Handles secure credential verification, user provisioning, and signed session issuance."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.user_repo = UserRepository(db)

    def create_user(self, payload: UserCreate) -> SessionUserResponse:
        """Provision a user with scrypt password hashing (never stores or returns plaintext passwords)."""
        if self.user_repo.find_by_identifier(payload.username) or self.user_repo.find_by_identifier(payload.email):
            raise ConflictError("User with this username or email already exists.")

        doc = self.user_repo.create_or_update_user(
            {
                "username": payload.username,
                "email": payload.email,
                "full_name": payload.full_name,
                "role": payload.role.value,
                "allowed_facility_ids": list(payload.allowed_facility_ids),
                "password_hash": hash_password(payload.password),
                "is_active": payload.is_active,
            }
        )
        return SessionUserResponse(
            actor_id=doc["id"],
            username=doc["username"],
            email=doc["email"],
            full_name=doc.get("full_name") or "",
            role=UserRole(doc["role"]),
            allowed_facility_ids=list(doc.get("allowed_facility_ids", [])),
            authenticated_via="provisioned",
        )

    def login(self, req: LoginRequest) -> tuple[SessionUserResponse, str, str]:
        """Verify credentials in constant time and issue signed session + CSRF tokens."""
        settings = get_settings()
        if not settings.auth_secret_key:
            raise AuthenticationError(
                "Authentication provider is not configured (set AUTH_SECRET_KEY in backend/.env)."
            )

        user_doc = self.user_repo.find_by_identifier(req.identifier)
        stored_hash = user_doc.get("password_hash") if user_doc else None
        password_ok = verify_password(req.password, stored_hash)

        if not user_doc or not user_doc.get("is_active", True) or not password_ok:
            # Uniform generic message prevents username/email enumeration
            logger.warning("Failed login attempt", extra={"extra_data": {"identifier_present": bool(req.identifier)}})
            raise AuthenticationError("Invalid username or password.")

        role = UserRole(user_doc["role"])
        facilities = list(user_doc.get("allowed_facility_ids", []))
        ttl = settings.auth_token_ttl_seconds
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl)

        signed_token = create_signed_token(
            actor_id=user_doc["id"],
            role=role,
            allowed_facility_ids=facilities,
            secret_key=settings.auth_secret_key,
            ttl_seconds=ttl,
            username=user_doc.get("username"),
            email=user_doc.get("email"),
            full_name=user_doc.get("full_name"),
        )
        csrf_token = secrets.token_urlsafe(32)
        session_user = SessionUserResponse(
            actor_id=user_doc["id"],
            username=user_doc.get("username"),
            email=user_doc.get("email"),
            full_name=user_doc.get("full_name"),
            role=role,
            allowed_facility_ids=facilities,
            expires_at=expires_at,
            authenticated_via="cookie",
        )
        logger.info("User authenticated", extra={"extra_data": {"actor_id": user_doc["id"], "role": role.value}})
        return session_user, signed_token, csrf_token

    @staticmethod
    def to_session_response(principal: AuthenticatedPrincipal) -> SessionUserResponse:
        return SessionUserResponse(
            actor_id=principal.actor_id,
            username=principal.username,
            email=principal.email,
            full_name=principal.full_name,
            role=principal.role,
            allowed_facility_ids=list(principal.allowed_facility_ids),
            expires_at=principal.expires_at,
            authenticated_via=principal.authenticated_via,
        )
