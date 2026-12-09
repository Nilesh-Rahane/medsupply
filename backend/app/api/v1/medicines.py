"""Medicine catalog endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, Query
from app.core.auth import AuthenticatedPrincipal, get_current_principal
from app.core.database import db_manager
from app.models.common import MedicineCategory, PaginatedResponse
from app.models.medicine import MedicineResponse
from app.services.medicine_service import MedicineService

router = APIRouter()


@router.get("", response_model=PaginatedResponse[MedicineResponse])
def list_medicines(
    category: Optional[MedicineCategory] = Query(default=None),
    is_critical: Optional[bool] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[MedicineResponse]:
    """List essential medicines with optional category/criticality filtering and pagination."""
    db = db_manager.get_db()
    service = MedicineService(db)
    return service.list_medicines(
        category=category.value if category else None,
        is_critical=is_critical,
        page=page,
        page_size=page_size,
    )
