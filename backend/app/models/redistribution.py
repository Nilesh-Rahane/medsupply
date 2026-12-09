"""Smart redistribution proposal, lifecycle workflow, and execution Pydantic v2 schemas."""

from datetime import date, datetime, timezone
from typing import Any, Optional
from pydantic import BaseModel, Field, model_validator

from app.models.common import SimulatedBaseModel, TransferStatus


class RedistributionOptimizeRequest(BaseModel):
    medicine_id: Optional[str] = None
    planning_horizon_days: int = Field(default=14, ge=1, le=90)
    recipient_coverage_days: int = Field(default=14, ge=1, le=90)
    min_remaining_shelf_life_days: int = Field(default=14, ge=1, le=365)
    max_distance_km: float = Field(default=250.0, gt=0.0, le=5000.0)
    require_full_satisfaction: bool = False


class TransferApproveRequest(BaseModel):
    approval_notes: Optional[str] = Field(default=None, max_length=500)


class TransferRejectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class TransferCancelRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class TransferDispatchRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    dispatch_notes: Optional[str] = Field(default=None, max_length=500)


class TransferCompleteRequest(BaseModel):
    idempotency_key: str = Field(..., min_length=4, max_length=128)
    actual_received_quantity: int = Field(..., ge=0)
    discrepancy_reason: Optional[str] = Field(default=None, max_length=500)
    reconcile_undelivered_to_donor: bool = True
    allow_over_receipt_exception: bool = False
    completion_notes: Optional[str] = Field(default=None, max_length=500)


class TransferProposalBase(SimulatedBaseModel):
    proposal_code: str = Field(..., min_length=2, max_length=96)
    run_id: str = Field(default="manual", min_length=1)
    run_date: Optional[date] = None
    source_facility_id: str = Field(..., min_length=1)
    source_facility_code: str = Field(default="")
    source_facility_name: str = Field(default="")
    target_facility_id: str = Field(..., min_length=1)
    target_facility_code: str = Field(default="")
    target_facility_name: str = Field(default="")
    medicine_id: str = Field(..., min_length=1)
    medicine_sku: str = Field(default="")
    medicine_name: str = Field(default="")
    batch_id: Optional[str] = None
    batch_number: Optional[str] = None
    quantity: int = Field(..., gt=0)
    transport_mode: str = Field(default="refrigerated_van", min_length=2, max_length=64)
    distance_km: float = Field(..., ge=0.0)
    estimated_transit_hours: float = Field(..., ge=0.0)
    transport_cost: float = Field(..., ge=0.0)
    expiry_risk_saved: float = Field(default=0.0, ge=0.0)
    optimization_score: float = Field(default=0.0)
    solver_status: str = Field(default="OPTIMAL")
    constraint_validation_status: str = Field(default="PASSED")
    status: TransferStatus = TransferStatus.PENDING
    previous_status: Optional[str] = None
    version: int = Field(default=1, ge=1)
    human_approved: bool = False
    transfer_executed: bool = False
    rationale: str = Field(..., min_length=1, max_length=500)
    explanation_details: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: Optional[str] = None
    actor_id: Optional[str] = None
    actor_role: Optional[str] = None
    expires_at: Optional[datetime] = None
    source_inventory_snapshot: Optional[dict[str, Any]] = None

    @model_validator(mode="after")
    def validate_distinct_facilities(self) -> "TransferProposalBase":
        if self.source_facility_id == self.target_facility_id:
            raise ValueError("source_facility_id and target_facility_id must be distinct")
        return self


class TransferProposalCreate(TransferProposalBase):
    pass


class TransferProposalResponse(TransferProposalBase):
    id: str = Field(..., min_length=1)
    reviewed_by: Optional[str] = None
    reviewed_at: Optional[datetime] = None
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    approval_notes: Optional[str] = None
    rejected_by: Optional[str] = None
    rejected_at: Optional[datetime] = None
    rejection_reason: Optional[str] = None
    cancelled_by: Optional[str] = None
    cancelled_at: Optional[datetime] = None
    cancellation_reason: Optional[str] = None
    dispatched_by: Optional[str] = None
    dispatched_at: Optional[datetime] = None
    execution_reference: Optional[str] = None
    completed_by: Optional[str] = None
    completed_at: Optional[datetime] = None
    actual_received_quantity: Optional[int] = None
    discrepancy_reason: Optional[str] = None
    workflow_history: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TransferExecutionResponse(SimulatedBaseModel):
    id: str
    transfer_id: str
    proposal_code: str
    execution_reference: str
    source_facility_id: str
    target_facility_id: str
    medicine_id: str
    batch_id: Optional[str] = None
    batch_number: Optional[str] = None
    dispatched_quantity: int = Field(..., gt=0)
    actual_received_quantity: Optional[int] = None
    undelivered_quantity: int = Field(default=0, ge=0)
    discrepancy_reason: Optional[str] = None
    status: TransferStatus
    dispatched_by: str
    dispatched_at: datetime
    completed_by: Optional[str] = None
    completed_at: Optional[datetime] = None
    idempotency_key: str


class MedicineOptimizationSummaryItem(BaseModel):
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    solver_status: str
    objective_score: float
    constraints_valid: bool
    constraint_violations: list[str] = Field(default_factory=list)
    total_units_proposed: int = Field(..., ge=0)
    total_demand_evaluated: int = Field(..., ge=0)
    total_unmet_demand: int = Field(..., ge=0)
    recommendations_count: int = Field(..., ge=0)
    limitations: list[str] = Field(default_factory=list)


class RedistributionOptimizeResponse(BaseModel):
    run_id: str
    run_date: date
    medicines_evaluated: int = Field(..., ge=0)
    recommendations_created: int = Field(..., ge=0)
    total_units_recommended: int = Field(..., ge=0)
    total_unmet_demand: int = Field(..., ge=0)
    total_expiry_risk_saved: float = Field(..., ge=0.0)
    objective_weights: dict[str, int]
    solver_summary: list[MedicineOptimizationSummaryItem]
    recommendations: list[TransferProposalResponse]
    disclaimer: str = "Optimizer recommendations are derived from simulated inputs and configured weights; human approval is required before any transfer."
    data_label: str = "SIMULATED"


class RedistributionSummaryResponse(BaseModel):
    total_recommendations: int = Field(..., ge=0)
    pending_count: int = Field(..., ge=0)
    approved_count: int = Field(..., ge=0)
    in_transit_count: int = Field(default=0, ge=0)
    rejected_count: int = Field(..., ge=0)
    cancelled_count: int = Field(default=0, ge=0)
    completed_count: int = Field(..., ge=0)
    total_pending_units: int = Field(..., ge=0)
    total_transport_cost: float = Field(..., ge=0.0)
    total_expiry_risk_saved: float = Field(..., ge=0.0)
    top_recommendations: list[TransferProposalResponse]
    data_label: str = "SIMULATED"
