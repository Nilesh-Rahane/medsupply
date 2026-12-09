"""Inventory and facility stock endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, Query
from app.core.auth import AuthenticatedPrincipal, get_current_principal, resolve_facility_scope
from app.core.database import db_manager
from app.models.common import PaginatedResponse
from app.models.inventory import FacilityInventoryResponse, InventoryEnrichedItem
from app.services.inventory_service import InventoryService

router = APIRouter()


@router.get("", response_model=PaginatedResponse[InventoryEnrichedItem])
def list_inventory(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[InventoryEnrichedItem]:
    """List inventory enriched with facility/medicine metadata and consumption estimates."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    service = InventoryService(db)
    return service.list_inventory(
        facility_id=facility_id,
        medicine_id=medicine_id,
        page=page,
        page_size=page_size,
        allowed_facility_ids=allowed_ids,
    )


@router.get("/{facility_id}", response_model=FacilityInventoryResponse)
def get_facility_inventory(
    facility_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> FacilityInventoryResponse:
    """Return full inventory summary for a specific authorized facility."""
    resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    service = InventoryService(db)
    return service.get_inventory_by_facility(facility_id)
