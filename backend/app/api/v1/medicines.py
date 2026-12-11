"""Medicine catalog endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, Query
from app.core.auth import AuthenticatedPrincipal, UserRole, get_current_principal, require_roles
from app.core.database import db_manager
from app.models.common import MedicineCategory, PaginatedResponse
from app.models.medicine import MedicineCreateRequest, MedicineResponse, MedicineUpdateRequest
from app.services.medicine_service import MedicineService

router = APIRouter()


@router.get("", response_model=PaginatedResponse[MedicineResponse])
def list_medicines(
    category: Optional[MedicineCategory] = Query(default=None),
    is_critical: Optional[bool] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[MedicineResponse]:
    """List essential medicines with optional category/criticality/search filtering and pagination."""
    db = db_manager.get_db()
    service = MedicineService(db)
    return service.list_medicines(
        category=category.value if category else None,
        is_critical=is_critical,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get("/{medicine_id}", response_model=MedicineResponse)
def get_medicine(
    medicine_id: str,
    _principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> MedicineResponse:
    """Retrieve a single medicine record by ID."""
    db = db_manager.get_db()
    return MedicineService(db).get_medicine(medicine_id)


@router.post("", response_model=MedicineResponse, status_code=201)
def create_medicine(
    payload: MedicineCreateRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> MedicineResponse:
    """Admin-only endpoint to add a new medicine to the Medicine Master."""
    db = db_manager.get_db()
    return MedicineService(db).create_medicine(payload, actor=principal.actor_id)


@router.put("/{medicine_id}", response_model=MedicineResponse)
def update_medicine(
    medicine_id: str,
    payload: MedicineUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> MedicineResponse:
    """Admin-only endpoint to update a medicine in the Medicine Master."""
    db = db_manager.get_db()
    return MedicineService(db).update_medicine(medicine_id, payload, actor=principal.actor_id)
