"""Inventory and facility-level stock summary Pydantic v2 schemas."""

from datetime import datetime, timezone
from typing import Optional
from pydantic import BaseModel, Field, model_validator

from app.models.common import RiskLevel, SimulatedBaseModel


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
