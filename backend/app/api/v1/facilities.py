"""Healthcare facility management endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, Query
from app.core.auth import AuthenticatedPrincipal, get_current_principal, resolve_facility_scope
from app.core.database import db_manager
from app.models.common import FacilityType, PaginatedResponse
from app.models.facility import FacilityResponse
from app.services.facility_service import FacilityService

router = APIRouter()


@router.get("", response_model=PaginatedResponse[FacilityResponse])
def list_facilities(
    region: Optional[str] = Query(default=None),
    facility_type: Optional[FacilityType] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[FacilityResponse]:
    """List simulated healthcare facilities scoped to authorized facilities."""
    allowed_ids = resolve_facility_scope(principal)
    db = db_manager.get_db()
    service = FacilityService(db)
    return service.list_facilities(
        region=region,
        facility_type=facility_type.value if facility_type else None,
        page=page,
        page_size=page_size,
        allowed_facility_ids=allowed_ids,
    )
