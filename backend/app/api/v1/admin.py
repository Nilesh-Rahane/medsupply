"""Admin, user approval, and synthetic data seeding endpoints protected by ADMIN RBAC."""

from typing import Optional
from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel

from app.core.auth import AuthenticatedPrincipal, UserRole, require_roles
from app.core.database import db_manager
from app.models.common import SeedSummaryResponse
from app.models.user import (
    AccountStatus,
    AdminUserListResponse,
    UserApprovalRequest,
    UserRejectionRequest,
    UserStatusActionResponse,
)
from app.services.auth_service import AuthService
from app.services.seed_service import SeedService

router = APIRouter()


class SeedRequest(BaseModel):
    dry_run: bool = False
    overwrite_existing: bool = False


@router.get("/users", response_model=AdminUserListResponse)
def list_users(
    status: Optional[AccountStatus] = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> AdminUserListResponse:
    """Admin-only user directory supporting status filtering for pending approvals."""
    db = db_manager.get_db()
    return AuthService(db).list_users(status=status)


@router.post("/users/{user_id}/approve", response_model=UserStatusActionResponse)
def approve_user(
    user_id: str,
    payload: Optional[UserApprovalRequest] = Body(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> UserStatusActionResponse:
    """Admin-only approval endpoint assigning authorized role and validated facility scope."""
    req = payload or UserApprovalRequest()
    db = db_manager.get_db()
    return AuthService(db).approve_user(user_id=user_id, req=req, actor=principal)


@router.post("/users/{user_id}/reject", response_model=UserStatusActionResponse)
def reject_user(
    user_id: str,
    payload: Optional[UserRejectionRequest] = Body(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> UserStatusActionResponse:
    """Admin-only rejection endpoint blocking account login."""
    req = payload or UserRejectionRequest()
    db = db_manager.get_db()
    return AuthService(db).reject_user(user_id=user_id, req=req, actor=principal)


@router.post("/users/{user_id}/disable", response_model=UserStatusActionResponse)
def disable_user(
    user_id: str,
    payload: Optional[UserRejectionRequest] = Body(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> UserStatusActionResponse:
    """Admin-only disable endpoint immediately revoking account access."""
    req = payload or UserRejectionRequest()
    db = db_manager.get_db()
    return AuthService(db).disable_user(user_id=user_id, actor=principal, reason=req.reason)


@router.post("/seed", response_model=SeedSummaryResponse)
def seed_database(
    payload: Optional[SeedRequest] = Body(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> SeedSummaryResponse:
    """Admin-only simulated data seeder supporting dry-run and explicit overwrite protection."""
    req = payload or SeedRequest()
    db = db_manager.get_db()
    service = SeedService(db)
    return service.seed_all(
        actor=principal.actor_id,
        dry_run=req.dry_run,
        overwrite_existing=req.overwrite_existing,
    )
