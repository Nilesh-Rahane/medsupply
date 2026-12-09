"""Surplus detection Pydantic v2 schemas."""

from pydantic import BaseModel, Field


class SurplusItem(BaseModel):
    facility_id: str
    facility_code: str
    facility_name: str
    region: str
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    unit: str
    available_stock: int = Field(..., ge=0)
    usable_non_expired_stock: int = Field(..., ge=0)
    reserved_stock: int = Field(..., ge=0)
    expired_stock_excluded: int = Field(..., ge=0)
    near_expiry_usable_units: int = Field(..., ge=0)
    avg_daily_consumption: float = Field(..., ge=0.0)
    safety_stock: int = Field(..., ge=0)
    planning_horizon_days: int = Field(..., ge=1)
    expected_horizon_consumption: float = Field(..., ge=0.0)
    required_planning_stock: float = Field(..., ge=0.0)
    potential_surplus_units: int = Field(..., ge=0)
    transferable_surplus_units: int = Field(..., ge=0)
    estimated_surplus_value: float = Field(..., ge=0.0)
    has_surplus: bool
    is_authorization: bool = False
    indicator_type: str = "planning_indicator"
    explanation: str
    data_label: str = "SIMULATED"


class SurplusOverviewResponse(BaseModel):
    planning_horizon_days: int = Field(..., ge=1)
    total_inventory_records_evaluated: int = Field(..., ge=0)
    surplus_records_count: int = Field(..., ge=0)
    facilities_with_surplus_count: int = Field(..., ge=0)
    total_potential_surplus_units: int = Field(..., ge=0)
    total_transferable_surplus_units: int = Field(..., ge=0)
    total_near_expiry_surplus_units: int = Field(..., ge=0)
    total_estimated_surplus_value: float = Field(..., ge=0.0)
    top_surplus_items: list[SurplusItem]
    disclaimer: str = "SIMULATED PLANNING INDICATOR: Potential surplus identifies excess above safety stock and expected consumption; human approval is required before any transfer."
    data_label: str = "SIMULATED"
