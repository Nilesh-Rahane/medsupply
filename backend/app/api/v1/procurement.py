"""Intelligent procurement planning and approval lifecycle endpoints."""

import re
from typing import Optional
from fastapi import APIRouter, Body, Depends, Header, Query

from app.core.auth import (
    AuthenticatedPrincipal,
    UserRole,
    assert_facility_access,
    get_current_principal,
    require_roles,
    resolve_facility_scope,
)
from app.core.database import db_manager
from app.core.exceptions import ValidationDomainError
from app.core.rate_limiter import check_rate_limit
from app.models.common import PaginatedResponse, ProcurementStatus
from app.models.procurement import (
    ProcurementApproveRequest,
    ProcurementCancelRequest,
    ProcurementOrderResponse,
    ProcurementPlaceOrderRequest,
    ProcurementPlanRequest,
    ProcurementPlanResponse,
    ProcurementReceiveRequest,
    ProcurementRejectRequest,
    ProcurementSummaryResponse,
)
from app.services.procurement_service import ProcurementService
from app.services.procurement_workflow_service import ProcurementWorkflowService

router = APIRouter()

_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")


def _validate_idempotency_key(idempotency_key: str) -> str:
    cleaned = (idempotency_key or "").strip()
    if not _IDEMPOTENCY_RE.match(cleaned):
        raise ValidationDomainError(
            "Idempotency-Key header must be 8-128 characters using [A-Za-z0-9_.:-]."
        )
    return cleaned


@router.post("/plan", response_model=ProcurementPlanResponse)
def generate_procurement_plan(
    payload: Optional[ProcurementPlanRequest] = Body(default=None),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> ProcurementPlanResponse:
    """Generate deterministic procurement recommendations factoring forecasts, lead time, and incoming supply."""
    check_rate_limit("procurement_plan", principal.actor_id)
    validated_key = _validate_idempotency_key(idempotency_key)
    db = db_manager.get_db()
    return ProcurementService(db).generate_plan(
        request=payload,
        actor=principal.actor_id,
        actor_role=principal.role.value,
        idempotency_key=validated_key,
    )


@router.get("/summary", response_model=ProcurementSummaryResponse)
def get_procurement_summary(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> ProcurementSummaryResponse:
    """Return summary metrics across procurement recommendations and active purchase orders."""
    allowed_ids = resolve_facility_scope(principal)
    db = db_manager.get_db()
    return ProcurementService(db).get_summary(allowed_facility_ids=allowed_ids)


@router.get("/recommendations", response_model=PaginatedResponse[ProcurementOrderResponse])
@router.get("/orders", response_model=PaginatedResponse[ProcurementOrderResponse], include_in_schema=False)
def list_procurement_recommendations(
    status: Optional[ProcurementStatus] = Query(default=None),
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    urgency: Optional[str] = Query(default=None),
    run_id: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[ProcurementOrderResponse]:
    """List procurement recommendations and orders with filtering and pagination."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return ProcurementService(db).list_recommendations(
        status=status,
        facility_id=facility_id,
        medicine_id=medicine_id,
        urgency=urgency,
        run_id=run_id,
        page=page,
        page_size=page_size,
        allowed_facility_ids=allowed_ids,
    )


@router.get("/recommendations/{recommendation_id}", response_model=ProcurementOrderResponse)
def get_procurement_recommendation(
    recommendation_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> ProcurementOrderResponse:
    """Retrieve a single procurement recommendation by ID."""
    db = db_manager.get_db()
    rec = ProcurementService(db).get_recommendation(recommendation_id)
    assert_facility_access(principal, [rec.facility_id], "view procurement recommendation")
    return rec


@router.post("/recommendations/{recommendation_id}/approve", response_model=ProcurementOrderResponse)
def approve_procurement_recommendation(
    recommendation_id: str,
    payload: Optional[ProcurementApproveRequest] = Body(default=None),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER)),
) -> ProcurementOrderResponse:
    """Approve a pending/recommended procurement proposal without mutating inventory."""
    db = db_manager.get_db()
    return ProcurementWorkflowService(db).approve_recommendation(
        recommendation_id,
        payload or ProcurementApproveRequest(),
        principal,
    )


@router.post("/recommendations/{recommendation_id}/reject", response_model=ProcurementOrderResponse)
def reject_procurement_recommendation(
    recommendation_id: str,
    payload: ProcurementRejectRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER)),
) -> ProcurementOrderResponse:
    """Reject a pending/recommended procurement proposal with an explicit reason."""
    db = db_manager.get_db()
    return ProcurementWorkflowService(db).reject_recommendation(recommendation_id, payload, principal)


@router.post("/recommendations/{recommendation_id}/place-order", response_model=ProcurementOrderResponse)
def place_procurement_order(
    recommendation_id: str,
    payload: ProcurementPlaceOrderRequest,
    principal: AuthenticatedPrincipal = Depends(
        require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR)
    ),
) -> ProcurementOrderResponse:
    """Convert an approved procurement recommendation into an active purchase order."""
    db = db_manager.get_db()
    return ProcurementWorkflowService(db).place_order(recommendation_id, payload, principal)


@router.post("/recommendations/{recommendation_id}/receive", response_model=ProcurementOrderResponse)
def receive_procurement_order(
    recommendation_id: str,
    payload: ProcurementReceiveRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.INVENTORY_OPERATOR)),
) -> ProcurementOrderResponse:
    """Record full or partial receipt of an ordered purchase order and update inventory batches atomically."""
    db = db_manager.get_db()
    return ProcurementWorkflowService(db).receive_order(recommendation_id, payload, principal)


@router.post("/recommendations/{recommendation_id}/cancel", response_model=ProcurementOrderResponse)
def cancel_procurement_order(
    recommendation_id: str,
    payload: ProcurementCancelRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER)),
) -> ProcurementOrderResponse:
    """Cancel an approved or ordered procurement order with a required reason."""
    db = db_manager.get_db()
    return ProcurementWorkflowService(db).cancel_order(recommendation_id, payload, principal)
