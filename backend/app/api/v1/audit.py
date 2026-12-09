"""Workflow audit trail endpoints."""

from fastapi import APIRouter, Depends, Query

from app.core.auth import AuthenticatedPrincipal, UserRole, require_roles
from app.core.database import db_manager
from app.models.common import PaginatedResponse
from app.models.report import WorkflowAuditLogResponse
from app.services.audit_service import AuditService

router = APIRouter()


@router.get("/transfer/{transfer_id}", response_model=PaginatedResponse[WorkflowAuditLogResponse])
def get_transfer_audit_logs(
    transfer_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=200),
    _: AuthenticatedPrincipal = Depends(
        require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR, UserRole.VIEWER)
    ),
) -> PaginatedResponse[WorkflowAuditLogResponse]:
    """Return append-only sanitized audit trail for a transfer recommendation."""
    db = db_manager.get_db()
    return AuditService(db).get_transfer_audit_trail(transfer_id, page=page, page_size=page_size)
