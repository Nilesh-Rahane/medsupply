"""Smart resource redistribution optimization and lifecycle workflow endpoints."""

import re
from typing import Optional
from fastapi import APIRouter, Body, Depends, Header, Query

from app.core.auth import AuthenticatedPrincipal, UserRole, get_current_principal, require_roles
from app.core.database import db_manager
from app.core.exceptions import ValidationDomainError
from app.core.rate_limiter import check_rate_limit
from app.models.common import PaginatedResponse, TransferStatus
from app.models.redistribution import (
    RedistributionOptimizeRequest,
    RedistributionOptimizeResponse,
    RedistributionSummaryResponse,
    TransferApproveRequest,
    TransferCancelRequest,
    TransferCompleteRequest,
    TransferDispatchRequest,
    TransferExecutionResponse,
    TransferProposalResponse,
    TransferRejectRequest,
)
from app.services.redistribution_service import RedistributionService
from app.services.transfer_workflow_service import TransferWorkflowService

router = APIRouter()

_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")


def _validate_idempotency_key(idempotency_key: str) -> str:
    cleaned = (idempotency_key or "").strip()
    if not _IDEMPOTENCY_RE.match(cleaned):
        raise ValidationDomainError(
            "Idempotency-Key header must be 8-128 characters using [A-Za-z0-9_.:-]."
        )
    return cleaned


@router.post("/optimize", response_model=RedistributionOptimizeResponse)
def optimize_redistribution(
    payload: Optional[RedistributionOptimizeRequest] = Body(default=None),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> RedistributionOptimizeResponse:
    """Run Google OR-Tools CP-SAT redistribution optimization atomically without modifying inventory."""
    check_rate_limit("redistribution_optimize", principal.actor_id)
    validated_key = _validate_idempotency_key(idempotency_key)
    db = db_manager.get_db()
    return RedistributionService(db).optimize_redistribution(
        request=payload,
        actor=principal.actor_id,
        actor_role=principal.role.value,
        idempotency_key=validated_key,
    )


@router.get("/summary", response_model=RedistributionSummaryResponse)
def get_redistribution_summary(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> RedistributionSummaryResponse:
    """Return summary metrics across authorized persisted redistribution recommendations."""
    db = db_manager.get_db()
    return RedistributionService(db).get_summary(principal=principal)


@router.get("/recommendations", response_model=PaginatedResponse[TransferProposalResponse])
@router.get("/proposals", response_model=PaginatedResponse[TransferProposalResponse], include_in_schema=False)
def list_redistribution_recommendations(
    status: Optional[TransferStatus] = Query(default=None),
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    run_id: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[TransferProposalResponse]:
    """List persisted OR-Tools redistribution recommendations with filtering and pagination."""
    db = db_manager.get_db()
    return RedistributionService(db).list_recommendations(
        status=status,
        facility_id=facility_id,
        medicine_id=medicine_id,
        run_id=run_id,
        principal=principal,
        page=page,
        page_size=page_size,
    )


@router.get("/recommendations/{recommendation_id}", response_model=TransferProposalResponse)
def get_redistribution_recommendation(
    recommendation_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> TransferProposalResponse:
    """Retrieve a single redistribution recommendation by ID."""
    db = db_manager.get_db()
    return RedistributionService(db).get_recommendation(recommendation_id, principal=principal)


@router.post("/recommendations/{recommendation_id}/approve", response_model=TransferProposalResponse)
def approve_redistribution_recommendation(
    recommendation_id: str,
    payload: Optional[TransferApproveRequest] = Body(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER)),
) -> TransferProposalResponse:
    """Approve a pending transfer recommendation without mutating inventory."""
    db = db_manager.get_db()
    return TransferWorkflowService(db).approve_transfer(
        recommendation_id,
        payload or TransferApproveRequest(),
        principal,
    )


@router.post("/recommendations/{recommendation_id}/reject", response_model=TransferProposalResponse)
def reject_redistribution_recommendation(
    recommendation_id: str,
    payload: TransferRejectRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER)),
) -> TransferProposalResponse:
    """Reject a pending transfer recommendation with an explicit reason."""
    db = db_manager.get_db()
    return TransferWorkflowService(db).reject_transfer(recommendation_id, payload, principal)


@router.post("/recommendations/{recommendation_id}/cancel", response_model=TransferProposalResponse)
def cancel_redistribution_recommendation(
    recommendation_id: str,
    payload: TransferCancelRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER)),
) -> TransferProposalResponse:
    """Cancel an approved (non-dispatched) transfer recommendation with a required reason."""
    db = db_manager.get_db()
    return TransferWorkflowService(db).cancel_transfer(recommendation_id, payload, principal)


@router.post("/recommendations/{recommendation_id}/dispatch", response_model=TransferExecutionResponse)
def dispatch_redistribution_transfer(
    recommendation_id: str,
    payload: TransferDispatchRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.INVENTORY_OPERATOR)),
) -> TransferExecutionResponse:
    """Dispatch an approved transfer atomically with idempotency, safety-stock, and expiry revalidation."""
    db = db_manager.get_db()
    return TransferWorkflowService(db).dispatch_transfer(recommendation_id, payload, principal)


@router.post("/recommendations/{recommendation_id}/complete", response_model=TransferExecutionResponse)
def complete_redistribution_transfer(
    recommendation_id: str,
    payload: TransferCompleteRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.INVENTORY_OPERATOR)),
) -> TransferExecutionResponse:
    """Complete an in-transit transfer, crediting recipient stock and reconciling partial deliveries."""
    db = db_manager.get_db()
    return TransferWorkflowService(db).complete_transfer(recommendation_id, payload, principal)
