"""Inventory, stock transactions, and movement history endpoints."""

from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, Header, Query
from app.core.auth import (
    AuthenticatedPrincipal,
    UserRole,
    assert_facility_access,
    get_current_principal,
    require_roles,
    resolve_facility_scope,
)
from app.core.database import db_manager
from app.models.common import PaginatedResponse
from app.models.inventory import (
    FacilityInventoryResponse,
    InventoryEnrichedItem,
    InventoryMovementResponse,
    MovementType,
    ReceiveStockRequest,
    StockAdjustmentRequest,
    StockOutwardRequest,
    StockTransactionResponse,
)
from app.services.inventory_service import InventoryService
from app.services.inventory_transaction_service import InventoryTransactionService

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


@router.get("/movements", response_model=PaginatedResponse[InventoryMovementResponse])
def list_inventory_movements(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    batch_id: Optional[str] = Query(default=None),
    movement_type: Optional[MovementType] = Query(default=None),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(
        require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR, UserRole.VIEWER)
    ),
) -> PaginatedResponse[InventoryMovementResponse]:
    """List append-only inventory movement audit history scoped to authorized facilities."""
    allowed_ids = resolve_facility_scope(principal, facility_id)
    db = db_manager.get_db()
    return InventoryTransactionService(db).list_movements(
        allowed_facility_ids=allowed_ids,
        facility_id=facility_id,
        medicine_id=medicine_id,
        batch_id=batch_id,
        movement_type=movement_type,
        start_date=start_date,
        end_date=end_date,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.post("/receive", response_model=StockTransactionResponse, status_code=201)
def receive_stock(
    payload: ReceiveStockRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.INVENTORY_OPERATOR)),
) -> StockTransactionResponse:
    """Receive stock inward into facility inventory and batch tracking (idempotent)."""
    assert_facility_access(principal, [payload.facility_id], "receive stock")
    db = db_manager.get_db()
    return InventoryTransactionService(db).receive_stock(payload, principal=principal, idempotency_key=idempotency_key)


@router.post("/outward", response_model=StockTransactionResponse)
def issue_stock(
    payload: StockOutwardRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.INVENTORY_OPERATOR)),
) -> StockTransactionResponse:
    """Issue stock outward using FEFO or manual non-expired batch selection (idempotent)."""
    assert_facility_access(principal, [payload.facility_id], "issue stock")
    db = db_manager.get_db()
    return InventoryTransactionService(db).issue_stock(payload, principal=principal, idempotency_key=idempotency_key)


@router.post("/adjust", response_model=StockTransactionResponse)
def adjust_stock(
    payload: StockAdjustmentRequest,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN, UserRole.FACILITY_MANAGER)),
) -> StockTransactionResponse:
    """Authorized physical count stock adjustment (ADMIN or FACILITY_MANAGER only, idempotent)."""
    assert_facility_access(principal, [payload.facility_id], "adjust stock")
    db = db_manager.get_db()
    return InventoryTransactionService(db).adjust_stock(payload, principal=principal, idempotency_key=idempotency_key)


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
