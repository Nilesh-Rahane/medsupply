"""Intelligent procurement planning and approval lifecycle Pydantic v2 schemas."""

from datetime import date, datetime, timezone
from typing import Any, Optional
from pydantic import BaseModel, Field, model_validator

from app.models.common import ProcurementStatus, SimulatedBaseModel


class ProcurementPlanRequest(BaseModel):
    facility_id: Optional[str] = None
    medicine_id: Optional[str] = None
    planning_horizon_days: int = Field(default=14, ge=1, le=90)
    include_approved_transfers: bool = True


class ProcurementApproveRequest(BaseModel):
    approved_qty: Optional[int] = Field(default=None, gt=0)
    approval_notes: Optional[str] = Field(default=None, max_length=500)


class ProcurementRejectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class ProcurementCancelRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class ProcurementPlaceOrderRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    ordered_qty: Optional[int] = Field(default=None, gt=0)
    supplier_name: str = Field(default="SIMULATED_UNASSIGNED_SUPPLIER", min_length=2, max_length=120)
    expected_delivery_date: Optional[date] = None
    order_notes: Optional[str] = Field(default=None, max_length=500)


class ProcurementReceiveRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    actual_received_quantity: int = Field(..., gt=0)
    batch_number: Optional[str] = Field(default=None, min_length=2, max_length=48)
    manufacture_date: Optional[date] = None
    expiry_date: Optional[date] = None
    discrepancy_reason: Optional[str] = Field(default=None, max_length=500)
    allow_over_receipt_exception: bool = False
    receipt_notes: Optional[str] = Field(default=None, max_length=500)


class ProcurementOrderBase(SimulatedBaseModel):
    po_number: str = Field(..., min_length=2, max_length=96)
    run_id: str = Field(default="manual", min_length=1)
    run_date: Optional[date] = None
    facility_id: str = Field(..., min_length=1)
    facility_code: str = Field(default="")
    facility_name: str = Field(default="")
    medicine_id: str = Field(..., min_length=1)
    medicine_sku: str = Field(default="")
    medicine_name: str = Field(default="")
    unit: str = Field(default="units")
    recommended_qty: int = Field(..., gt=0)
    approved_qty: Optional[int] = Field(default=None, ge=0)
    ordered_qty: Optional[int] = Field(default=None, ge=0)
    actual_received_quantity: Optional[int] = Field(default=None, ge=0)
    unit_cost: float = Field(..., gt=0.0)
    total_cost: float = Field(..., ge=0.0)
    lead_time_days: int = Field(..., ge=1, le=180)
    expected_delivery_date: date
    recommended_order_date: Optional[date] = None
    urgency: str = Field(default="PLANNED")
    risk_without_procurement: str = Field(default="watch")
    demand_during_lead_time: float = Field(default=0.0, ge=0.0)
    expected_stock_on_delivery: float = Field(default=0.0)
    expected_stock_after_procurement: float = Field(default=0.0)
    explanation: str = Field(default="")
    calculation_breakdown: dict[str, Any] = Field(default_factory=dict)
    status: ProcurementStatus = ProcurementStatus.RECOMMENDED
    previous_status: Optional[str] = None
    version: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def validate_costs(self) -> "ProcurementOrderBase":
        if self.total_cost < 0:
            raise ValueError("total_cost must be non-negative")
        return self


class ProcurementOrderCreate(ProcurementOrderBase):
    pass


class ProcurementOrderResponse(ProcurementOrderBase):
    id: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    approval_notes: Optional[str] = None
    rejected_by: Optional[str] = None
    rejected_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    purchase_order_reference: Optional[str] = None
    supplier_name: Optional[str] = None
    ordered_by: Optional[str] = None
    ordered_at: Optional[datetime] = None
    received_by: Optional[str] = None
    received_at: Optional[datetime] = None
    discrepancy_reason: Optional[str] = None
    cancelled_by: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    workflow_history: list[dict[str, Any]] = Field(default_factory=list)


class ProcurementPlanResponse(BaseModel):
    run_id: str
    run_date: date
    planning_horizon_days: int = Field(..., ge=1)
    pairs_evaluated: int = Field(..., ge=0)
    recommendations_count: int = Field(..., ge=0)
    immediate_count: int = Field(..., ge=0)
    urgent_count: int = Field(..., ge=0)
    planned_count: int = Field(..., ge=0)
    total_recommended_units: int = Field(..., ge=0)
    total_estimated_cost: float = Field(..., ge=0.0)
    recommendations: list[ProcurementOrderResponse]
    data_label: str = "SIMULATED"


class ProcurementSummaryResponse(BaseModel):
    total_recommendations: int = Field(..., ge=0)
    recommended_status_count: int = Field(..., ge=0)
    ordered_or_approved_count: int = Field(..., ge=0)
    received_count: int = Field(default=0, ge=0)
    rejected_count: int = Field(default=0, ge=0)
    cancelled_count: int = Field(default=0, ge=0)
    immediate_count: int = Field(..., ge=0)
    urgent_count: int = Field(..., ge=0)
    planned_count: int = Field(..., ge=0)
    total_recommended_units: int = Field(..., ge=0)
    total_estimated_cost: float = Field(..., ge=0.0)
    top_recommendations: list[ProcurementOrderResponse]
    data_label: str = "SIMULATED"
