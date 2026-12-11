"""Inventory, stock transactions, and movement history Pydantic v2 schemas."""

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.common import RiskLevel, SimulatedBaseModel


class MovementType(str, Enum):
    INWARD = "INWARD"
    OUTWARD = "OUTWARD"
    ADJUSTMENT = "ADJUSTMENT"


class IssueType(str, Enum):
    AUTHORIZED_USAGE = "AUTHORIZED_USAGE"
    DEPARTMENT_ISSUE = "DEPARTMENT_ISSUE"
    APPROVED_TRANSFER = "APPROVED_TRANSFER"
    OTHER = "OTHER"


class InventoryBase(SimulatedBaseModel):
    facility_id: str = Field(..., min_length=1)
    medicine_id: str = Field(..., min_length=1)
    quantity_on_hand: int = Field(..., ge=0)
    quantity_reserved: int = Field(default=0, ge=0)
    safety_stock: int = Field(..., ge=0)
    reorder_point: int = Field(..., ge=0)
    max_capacity: int = Field(..., gt=0)
    lead_time_days: int = Field(..., ge=1, le=180)

    @model_validator(mode="after")
    def validate_stock_bounds(self) -> "InventoryBase":
        if self.quantity_reserved > self.quantity_on_hand:
            raise ValueError("quantity_reserved cannot exceed quantity_on_hand")
        if self.safety_stock > self.max_capacity:
            raise ValueError("safety_stock cannot exceed max_capacity")
        return self


class InventoryCreate(InventoryBase):
    pass


class InventoryResponse(InventoryBase):
    id: str = Field(..., min_length=1)
    available_quantity: int = Field(..., ge=0)
    last_updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InventoryEnrichedItem(BaseModel):
    id: str
    facility_id: str
    facility_code: str
    facility_name: str
    region: str
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    category: str
    unit: str
    is_critical: bool
    requires_cold_chain: bool
    quantity_on_hand: int = Field(..., ge=0)
    quantity_reserved: int = Field(..., ge=0)
    available_quantity: int = Field(..., ge=0)
    safety_stock: int = Field(..., ge=0)
    reorder_point: int = Field(..., ge=0)
    max_capacity: int = Field(..., gt=0)
    lead_time_days: int = Field(..., ge=1)
    avg_daily_consumption: float = Field(..., ge=0.0)
    days_of_inventory_remaining: Optional[float] = Field(default=None, ge=0.0)
    stock_status: RiskLevel
    indicator_type: str = "calculated_risk_indicator"
    is_simulated: bool = True
    data_label: str = "SIMULATED"
    last_updated_at: datetime


class FacilityInventoryResponse(BaseModel):
    facility_id: str
    facility_code: str
    facility_name: str
    region: str
    facility_type: str
    cold_chain_capable: bool
    total_skus: int = Field(..., ge=0)
    total_units_on_hand: int = Field(..., ge=0)
    total_available_units: int = Field(..., ge=0)
    critical_items_count: int = Field(..., ge=0)
    items: list[InventoryEnrichedItem]
    data_label: str = "SIMULATED"


class ReceiveStockRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    facility_id: str = Field(..., min_length=1)
    medicine_id: str = Field(..., min_length=1)
    batch_number: str = Field(..., min_length=2, max_length=48)
    quantity_received: int = Field(..., gt=0, le=1_000_000)
    unit: Optional[str] = Field(default=None, max_length=32)
    manufacture_date: date
    expiry_date: date
    supplier: str = Field(..., min_length=2, max_length=120)
    purchase_order_reference: Optional[str] = Field(default=None, max_length=64)
    invoice_number: Optional[str] = Field(default=None, max_length=64)
    unit_purchase_price: float = Field(..., gt=0.0)
    received_date: date
    remarks: Optional[str] = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_dates(self) -> "ReceiveStockRequest":
        if self.expiry_date <= self.manufacture_date:
            raise ValueError("expiry_date must be strictly after manufacture_date")
        if self.expiry_date <= datetime.now(timezone.utc).date():
            raise ValueError("expiry_date must be in the future for newly received stock")
        return self


class StockOutwardRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    facility_id: str = Field(..., min_length=1)
    medicine_id: str = Field(..., min_length=1)
    batch_id: Optional[str] = Field(default=None)
    use_fefo: bool = True
    quantity_issued: int = Field(..., gt=0, le=1_000_000)
    issue_date: date
    issue_type: IssueType
    reference_number: str = Field(..., min_length=2, max_length=64)
    authorized_by: Optional[str] = Field(default=None, max_length=120)
    remarks: Optional[str] = Field(default=None, max_length=500)


class StockAdjustmentRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    facility_id: str = Field(..., min_length=1)
    medicine_id: str = Field(..., min_length=1)
    batch_id: str = Field(..., min_length=1)
    counted_quantity: int = Field(..., ge=0, le=1_000_000)
    reason: str = Field(..., min_length=5, max_length=500)
    supporting_reference: str = Field(..., min_length=2, max_length=64)
    authorized_by: Optional[str] = Field(default=None, max_length=120)
    remarks: Optional[str] = Field(default=None, max_length=500)


class InventoryMovementResponse(BaseModel):
    id: str
    facility_id: str
    facility_name: str = ""
    medicine_id: str
    medicine_name: str = ""
    medicine_sku: str = ""
    batch_id: Optional[str] = None
    batch_number: Optional[str] = None
    movement_type: str
    previous_quantity: int = Field(..., ge=0)
    quantity_changed: int
    new_quantity: int = Field(..., ge=0)
    actor_id: str
    actor_role: Optional[str] = None
    timestamp: datetime
    reason: Optional[str] = None
    reference_number: Optional[str] = None
    idempotency_key: Optional[str] = None
    data_label: str = "OPERATIONAL"
    details: dict[str, Any] = Field(default_factory=dict)


class StockTransactionResponse(BaseModel):
    movement_type: MovementType
    facility_id: str
    medicine_id: str
    inventory_on_hand: int = Field(..., ge=0)
    inventory_available: int = Field(..., ge=0)
    movements: list[InventoryMovementResponse]
    idempotency_key: str
    message: str
