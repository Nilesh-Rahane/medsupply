"""Expiry batch and Expiry Intelligence Pydantic v2 schemas."""

from datetime import date, datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field, model_validator

from app.models.common import BatchStatus, SimulatedBaseModel


class ExpiryStatus(str, Enum):
    EXPIRED = "EXPIRED"
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    UPCOMING = "UPCOMING"
    HEALTHY = "HEALTHY"


class ExpiryBatchBase(SimulatedBaseModel):
    batch_number: str = Field(..., min_length=2, max_length=48)
    facility_id: str = Field(..., min_length=1)
    medicine_id: str = Field(..., min_length=1)
    inventory_id: str = Field(..., min_length=1)
    quantity: int = Field(..., ge=0)
    reserved_quantity: int = Field(default=0, ge=0)
    manufacture_date: date
    expiry_date: date
    unit_cost: float = Field(..., gt=0.0)
    status: BatchStatus = BatchStatus.ACTIVE

    @model_validator(mode="after")
    def validate_batch(self) -> "ExpiryBatchBase":
        if self.reserved_quantity > self.quantity:
            raise ValueError("reserved_quantity cannot exceed quantity")
        if self.expiry_date <= self.manufacture_date:
            raise ValueError("expiry_date must be strictly after manufacture_date")
        if self.expiry_date < date(2020, 1, 1):
            raise ValueError("expiry_date is unrealistically old")
        return self


class ExpiryBatchCreate(ExpiryBatchBase):
    validate_not_expired: bool = False

    @model_validator(mode="after")
    def check_not_expired_if_requested(self) -> "ExpiryBatchCreate":
        if self.validate_not_expired and self.expiry_date <= date.today():
            raise ValueError("expiry_date must be in the future for newly received batches")
        return self


class ExpiryBatchResponse(ExpiryBatchBase):
    id: str = Field(..., min_length=1)
    created_at: Optional[datetime] = Field(default_factory=lambda: datetime.now(timezone.utc))


class ExpiryBatchAnalysisItem(BaseModel):
    batch_id: str
    batch_number: str
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    medicine_sku: str
    quantity_on_hand: int = Field(..., ge=0)
    reserved_quantity: int = Field(..., ge=0)
    available_quantity: int = Field(..., ge=0)
    expiry_date: date
    days_until_expiry: int
    expiry_status: ExpiryStatus
    unit_cost: float = Field(..., gt=0.0)
    at_risk_value: float = Field(..., ge=0.0)
    is_transferable: bool
    recommended_action: str
    is_simulated: bool = True
    data_label: str = "SIMULATED"


class ExpiryWindowSummary(BaseModel):
    window_label: str
    batch_count: int = Field(..., ge=0)
    available_units: int = Field(..., ge=0)
    estimated_value: float = Field(..., ge=0.0)


class ExpiryByEntitySummary(BaseModel):
    entity_id: str
    entity_name: str
    expired_units: int = Field(..., ge=0)
    expiring_30d_units: int = Field(..., ge=0)
    expiring_90d_units: int = Field(..., ge=0)
    at_risk_value_30d: float = Field(..., ge=0.0)
    batch_count: int = Field(..., ge=0)


class ExpiryTrendPoint(BaseModel):
    month: str
    batch_count: int = Field(..., ge=0)
    available_units: int = Field(..., ge=0)
    estimated_value: float = Field(..., ge=0.0)


class ExpiryOverviewResponse(BaseModel):
    reference_date: date
    total_batches_analyzed: int = Field(..., ge=0)
    total_available_units: int = Field(..., ge=0)
    expired_batches_count: int = Field(..., ge=0)
    expired_units: int = Field(..., ge=0)
    expired_value: float = Field(..., ge=0.0)
    expiring_within_7_days: ExpiryWindowSummary
    expiring_within_15_days: ExpiryWindowSummary
    expiring_within_30_days: ExpiryWindowSummary
    expiring_within_60_days: ExpiryWindowSummary
    expiring_within_90_days: ExpiryWindowSummary
    status_distribution: dict[str, int]
    expiring_by_medicine: list[ExpiryByEntitySummary]
    expiring_by_facility: list[ExpiryByEntitySummary]
    expiry_trends: list[ExpiryTrendPoint]
    fefo_note: str = "Batches are prioritized First-Expiry-First-Out (FEFO). Expired and reserved stock are excluded from transferable quantities."
    data_label: str = "SIMULATED"
