"""Authentication, signup, admin approval, and session business service."""

from datetime import datetime, timedelta, timezone
import logging
import secrets
from typing import Any, Optional
from pymongo.database import Database

from app.core.auth import (
    AuthenticatedPrincipal,
    UserRole,
    create_signed_token,
    hash_password,
    verify_password,
)
from app.core.config import get_settings
from app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationDomainError,
)
from app.models.common import AuditAction
from app.models.user import (
    AccountStatus,
    AdminUserListResponse,
    AdminUserResponse,
    LoginRequest,
    SessionUserResponse,
    SignupRequest,
    SignupResponse,
    UserApprovalRequest,
    UserCreate,
    UserRejectionRequest,
    UserStatusActionResponse,
)
from app.repositories.facility_repository import FacilityRepository
from app.repositories.user_repository import UserRepository
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)


class AuthService:
    """Handles credential verification, public signup, admin approval, and signed session issuance."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.user_repo = UserRepository(db)
        self.audit_service = AuditService(db)

    @staticmethod
    def _derive_account_status(user_doc: dict[str, Any]) -> AccountStatus:
        raw_status = (user_doc.get("status") or "").strip().lower()
        if raw_status in {s.value for s in AccountStatus}:
            return AccountStatus(raw_status)
        return AccountStatus.APPROVED if user_doc.get("is_active", True) else AccountStatus.DISABLED

    @classmethod
    def _to_admin_user_response(cls, doc: dict[str, Any]) -> AdminUserResponse:
        return AdminUserResponse(
            id=doc["id"],
            username=doc.get("username"),
            email=doc.get("email"),
            full_name=doc.get("full_name") or "",
            organization=doc.get("organization") or "",
            role=UserRole(doc["role"]),
            status=cls._derive_account_status(doc),
            allowed_facility_ids=list(doc.get("allowed_facility_ids", [])),
            is_active=bool(doc.get("is_active", True)),
            created_at=doc.get("created_at"),
            updated_at=doc.get("updated_at"),
            reviewed_by=doc.get("reviewed_by"),
            reviewed_at=doc.get("reviewed_at"),
            review_notes=doc.get("review_notes"),
        )

    def create_user(self, payload: UserCreate) -> SessionUserResponse:
        """Provision a user with scrypt password hashing (never stores or returns plaintext passwords)."""
        if self.user_repo.find_by_identifier(payload.username) or self.user_repo.find_by_identifier(payload.email):
            raise ConflictError("User with this username or email already exists.")

        status_val = AccountStatus.APPROVED.value if payload.is_active else AccountStatus.DISABLED.value
        doc = self.user_repo.create_or_update_user(
            {
                "username": payload.username,
                "email": payload.email,
                "full_name": payload.full_name,
                "organization": payload.organization,
                "role": payload.role.value,
                "status": status_val,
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

    def signup(self, req: SignupRequest) -> SignupResponse:
        """Register a new public user in PENDING state with strict server-side VIEWER defaults."""
        if self.user_repo.find_by_identifier(req.email):
            raise ConflictError("An account with this email address already exists.")

        doc = self.user_repo.create_or_update_user(
            {
                "username": req.email,
                "email": req.email,
                "full_name": req.full_name,
                "organization": req.organization,
                "role": UserRole.VIEWER.value,
                "status": AccountStatus.PENDING.value,
                "allowed_facility_ids": [],
                "password_hash": hash_password(req.password),
                "is_active": False,
            }
        )
        self.audit_service.record_action(
            action=AuditAction.USER_REGISTERED,
            entity_type="user",
            entity_id=doc["id"],
            actor=req.email,
            after_state={
                "email": doc["email"],
                "organization": doc.get("organization", ""),
                "role": UserRole.VIEWER.value,
                "status": AccountStatus.PENDING.value,
            },
        )
        logger.info("Public signup submitted", extra={"extra_data": {"actor_id": doc["id"]}})
        return SignupResponse(email=doc["email"])

    def login(self, req: LoginRequest) -> tuple[SessionUserResponse, str, str]:
        """Verify credentials in constant time, enforce account status, and issue signed session + CSRF tokens."""
        settings = get_settings()
        if not settings.auth_secret_key:
            raise AuthenticationError(
                "Authentication provider is not configured (set AUTH_SECRET_KEY in backend/.env)."
            )

        user_doc = self.user_repo.find_by_identifier(req.identifier)
        stored_hash = user_doc.get("password_hash") if user_doc else None
        password_ok = verify_password(req.password, stored_hash)

        if not user_doc or not password_ok:
            # Uniform generic message prevents username/email enumeration
            logger.warning("Failed login attempt", extra={"extra_data": {"identifier_present": bool(req.identifier)}})
            raise AuthenticationError("Invalid username or password.")

        account_status = self._derive_account_status(user_doc)
        if account_status == AccountStatus.PENDING:
            raise AuthorizationError(
                "Your account is pending administrator approval.",
                details={"account_status": AccountStatus.PENDING.value},
            )
        if account_status == AccountStatus.REJECTED:
            raise AuthorizationError(
                "Your registration request was not approved. Please contact an administrator.",
                details={"account_status": AccountStatus.REJECTED.value},
            )
        if account_status == AccountStatus.DISABLED or not user_doc.get("is_active", True):
            raise AuthorizationError(
                "Your account has been disabled. Please contact an administrator.",
                details={"account_status": AccountStatus.DISABLED.value},
            )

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

    def list_users(self, status: Optional[AccountStatus] = None) -> AdminUserListResponse:
        """List all user accounts for Admin review (never exposes password hashes)."""
        docs = self.user_repo.list_users(status=status.value if status else None)
        items = [self._to_admin_user_response(doc) for doc in docs]
        return AdminUserListResponse(items=items, total=len(items))

    def approve_user(
        self,
        user_id: str,
        req: UserApprovalRequest,
        actor: AuthenticatedPrincipal,
    ) -> UserStatusActionResponse:
        """Approve a user account, assign authorized role and validated facility scope, and audit."""
        if user_id == actor.actor_id:
            raise AuthorizationError("Administrators cannot approve their own account.")

        existing = self.user_repo.find_by_id(user_id)
        if not existing:
            raise NotFoundError(f"User '{user_id}' not found.")

        facilities = list(dict.fromkeys(fid.strip() for fid in req.allowed_facility_ids if fid.strip()))
        if facilities:
            found_map = FacilityRepository(self.db).get_by_ids(facilities)
            missing = [fid for fid in facilities if fid not in found_map]
            if missing:
                raise ValidationDomainError(f"Unknown facility ID(s): {', '.join(missing)}")

        now = datetime.now(timezone.utc)
        before_status = self._derive_account_status(existing).value
        updated = self.user_repo.update_user_fields(
            user_id,
            {
                "status": AccountStatus.APPROVED.value,
                "is_active": True,
                "role": req.role.value,
                "allowed_facility_ids": facilities,
                "reviewed_by": actor.actor_id,
                "reviewed_at": now,
                "review_notes": req.notes,
            },
        )
        if not updated:
            raise NotFoundError(f"User '{user_id}' not found.")

        self.audit_service.record_action(
            action=AuditAction.USER_APPROVED,
            entity_type="user",
            entity_id=user_id,
            actor=actor.actor_id,
            before_state={
                "status": before_status,
                "role": existing.get("role"),
                "allowed_facility_ids": existing.get("allowed_facility_ids", []),
            },
            after_state={
                "status": AccountStatus.APPROVED.value,
                "role": req.role.value,
                "allowed_facility_ids": facilities,
            },
            metadata={"notes": req.notes} if req.notes else {},
        )
        return UserStatusActionResponse(
            user=self._to_admin_user_response(updated),
            message="User account approved successfully.",
        )

    def reject_user(
        self,
        user_id: str,
        req: UserRejectionRequest,
        actor: AuthenticatedPrincipal,
    ) -> UserStatusActionResponse:
        """Reject a user registration and record audit entry."""
        if user_id == actor.actor_id:
            raise AuthorizationError("Administrators cannot reject their own account.")

        existing = self.user_repo.find_by_id(user_id)
        if not existing:
            raise NotFoundError(f"User '{user_id}' not found.")

        now = datetime.now(timezone.utc)
        before_status = self._derive_account_status(existing).value
        updated = self.user_repo.update_user_fields(
            user_id,
            {
                "status": AccountStatus.REJECTED.value,
                "is_active": False,
                "allowed_facility_ids": [],
                "reviewed_by": actor.actor_id,
                "reviewed_at": now,
                "review_notes": req.reason,
            },
        )
        if not updated:
            raise NotFoundError(f"User '{user_id}' not found.")

        self.audit_service.record_action(
            action=AuditAction.USER_REJECTED,
            entity_type="user",
            entity_id=user_id,
            actor=actor.actor_id,
            before_state={"status": before_status, "role": existing.get("role")},
            after_state={"status": AccountStatus.REJECTED.value},
            metadata={"reason": req.reason} if req.reason else {},
        )
        return UserStatusActionResponse(
            user=self._to_admin_user_response(updated),
            message="User registration rejected.",
        )

    def disable_user(
        self,
        user_id: str,
        actor: AuthenticatedPrincipal,
        reason: Optional[str] = None,
    ) -> UserStatusActionResponse:
        """Disable a user account so login and existing sessions are immediately blocked."""
        if user_id == actor.actor_id:
            raise AuthorizationError("Administrators cannot disable their own account.")

        existing = self.user_repo.find_by_id(user_id)
        if not existing:
            raise NotFoundError(f"User '{user_id}' not found.")

        now = datetime.now(timezone.utc)
        before_status = self._derive_account_status(existing).value
        updated = self.user_repo.update_user_fields(
            user_id,
            {
                "status": AccountStatus.DISABLED.value,
                "is_active": False,
                "reviewed_by": actor.actor_id,
                "reviewed_at": now,
                "review_notes": reason,
            },
        )
        if not updated:
            raise NotFoundError(f"User '{user_id}' not found.")

        self.audit_service.record_action(
            action=AuditAction.USER_DISABLED,
            entity_type="user",
            entity_id=user_id,
            actor=actor.actor_id,
            before_state={"status": before_status, "is_active": existing.get("is_active", True)},
            after_state={"status": AccountStatus.DISABLED.value, "is_active": False},
            metadata={"reason": reason} if reason else {},
        )
        return UserStatusActionResponse(
            user=self._to_admin_user_response(updated),
            message="User account disabled.",
        )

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
