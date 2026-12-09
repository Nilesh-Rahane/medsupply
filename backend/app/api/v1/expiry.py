"""Medicine expiry intelligence endpoints."""

from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, Query

from app.core.auth import AuthenticatedPrincipal, get_current_principal, resolve_facility_scope
from app.core.database import db_manager
from app.models.common import PaginatedResponse
from app.models.expiry import (
    ExpiryBatchAnalysisItem,
    ExpiryOverviewResponse,
    ExpiryStatus,
)
from app.services.expiry_service import ExpiryIntelligenceService

router = APIRouter()


@router.get("/overview", response_model=ExpiryOverviewResponse)
def get_expiry_overview(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> ExpiryOverviewResponse:
    """Return expiry windows (7/15/30/60/90 days + expired), distributions, and trends."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return ExpiryIntelligenceService(db).get_expiry_overview(
        facility_id=facility_id,
        medicine_id=medicine_id,
        allowed_facility_ids=allowed_ids,
    )


@router.get("/batches", response_model=PaginatedResponse[ExpiryBatchAnalysisItem])
def list_expiry_batches(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    status: Optional[ExpiryStatus] = Query(default=None),
    within_days: Optional[int] = Query(default=None, ge=0, le=3650),
    include_expired: bool = Query(default=True),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[ExpiryBatchAnalysisItem]:
    """Return paginated FEFO-ordered batch expiry analysis."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return ExpiryIntelligenceService(db).list_batches(
        facility_id=facility_id,
        medicine_id=medicine_id,
        expiry_status=status,
        within_days=within_days,
        include_expired=include_expired,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
        allowed_facility_ids=allowed_ids,
    )


@router.get("/critical", response_model=PaginatedResponse[ExpiryBatchAnalysisItem])
def list_critical_expiry_batches(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[ExpiryBatchAnalysisItem]:
    """Return expired and critically expiring (<= 7 days) batches ordered by FEFO."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return ExpiryIntelligenceService(db).get_critical_batches(
        facility_id=facility_id,
        medicine_id=medicine_id,
        page=page,
        page_size=page_size,
        allowed_facility_ids=allowed_ids,
    )
