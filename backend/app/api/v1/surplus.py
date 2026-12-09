"""Surplus inventory detection endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, Query

from app.core.auth import AuthenticatedPrincipal, get_current_principal, resolve_facility_scope
from app.core.database import db_manager
from app.models.common import PaginatedResponse
from app.models.surplus import SurplusItem, SurplusOverviewResponse
from app.services.surplus_service import SurplusDetectionService

router = APIRouter()


@router.get("/overview", response_model=SurplusOverviewResponse)
def get_surplus_overview(
    horizon_days: Optional[int] = Query(default=None, ge=1, le=180),
    top_limit: int = Query(default=10, ge=1, le=50),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> SurplusOverviewResponse:
    """Return surplus planning summary scoped to authorized facilities."""
    allowed_ids = resolve_facility_scope(principal)
    db = db_manager.get_db()
    return SurplusDetectionService(db).get_surplus_overview(
        planning_horizon_days=horizon_days,
        top_limit=top_limit,
        allowed_facility_ids=allowed_ids,
    )


@router.get("/facilities", response_model=PaginatedResponse[SurplusItem])
def list_surplus_facilities(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    horizon_days: Optional[int] = Query(default=None, ge=1, le=180),
    only_surplus: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[SurplusItem]:
    """Return facility × medicine surplus evaluations protecting safety stock and excluding expired/reserved stock."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return SurplusDetectionService(db).list_facility_surplus(
        facility_id=facility_id,
        medicine_id=medicine_id,
        planning_horizon_days=horizon_days,
        only_surplus=only_surplus,
        page=page,
        page_size=page_size,
        allowed_facility_ids=allowed_ids,
    )
