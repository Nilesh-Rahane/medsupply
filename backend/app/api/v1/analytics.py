"""Inventory and consumption analytics endpoints."""

from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, Query

from app.core.auth import AuthenticatedPrincipal, get_current_principal, resolve_facility_scope
from app.core.database import db_manager
from app.models.analytics import (
    AnalyticsOverviewResponse,
    ConsumptionAnalyticsResponse,
    FacilityAnalyticsDetailResponse,
    MedicineAnalyticsDetailResponse,
)
from app.models.common import PaginatedResponse, RiskLevel
from app.models.inventory import InventoryEnrichedItem
from app.services.analytics_service import InventoryAnalyticsService

router = APIRouter()


@router.get("/overview", response_model=AnalyticsOverviewResponse)
def get_analytics_overview(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> AnalyticsOverviewResponse:
    """Return stock, risk distribution, facility, and medicine analytics scoped to authorized facilities."""
    allowed_ids = resolve_facility_scope(principal)
    db = db_manager.get_db()
    return InventoryAnalyticsService(db).get_overview(
        start_date=start_date,
        end_date=end_date,
        allowed_facility_ids=allowed_ids,
    )


@router.get("/inventory", response_model=PaginatedResponse[InventoryEnrichedItem])
def get_inventory_analytics(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    status: Optional[RiskLevel] = Query(default=None),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[InventoryEnrichedItem]:
    """Return paginated inventory risk positions with filtering and date-bounded consumption."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return InventoryAnalyticsService(db).get_inventory_analytics(
        facility_id=facility_id,
        medicine_id=medicine_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        page=page,
        page_size=page_size,
        allowed_facility_ids=allowed_ids,
    )


@router.get("/inventory/{facility_id}", response_model=FacilityAnalyticsDetailResponse)
def get_facility_inventory_analytics(
    facility_id: str,
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> FacilityAnalyticsDetailResponse:
    """Return facility-wise inventory summary and item risk breakdown."""
    resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return InventoryAnalyticsService(db).get_facility_analytics(
        facility_id=facility_id,
        start_date=start_date,
        end_date=end_date,
    )


@router.get("/medicine/{medicine_id}", response_model=MedicineAnalyticsDetailResponse)
def get_medicine_analytics(
    medicine_id: str,
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> MedicineAnalyticsDetailResponse:
    """Return medicine-wise stock summary and facility positions scoped to authorized facilities."""
    allowed_ids = resolve_facility_scope(principal)
    db = db_manager.get_db()
    return InventoryAnalyticsService(db).get_medicine_analytics(
        medicine_id=medicine_id,
        start_date=start_date,
        end_date=end_date,
        allowed_facility_ids=allowed_ids,
    )


@router.get("/consumption", response_model=ConsumptionAnalyticsResponse)
def get_consumption_analytics(
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    top_limit: int = Query(default=10, ge=1, le=50),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> ConsumptionAnalyticsResponse:
    """Return daily consumption trends and top consumed medicines from MongoDB aggregations."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return InventoryAnalyticsService(db).get_consumption_analytics(
        start_date=start_date,
        end_date=end_date,
        facility_id=facility_id,
        medicine_id=medicine_id,
        top_limit=top_limit,
        allowed_facility_ids=allowed_ids,
    )
