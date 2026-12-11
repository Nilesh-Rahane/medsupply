"""Shared Pydantic v2 base schemas, enums, and pagination envelopes."""

from datetime import datetime, timezone
from enum import Enum
from typing import Generic, Optional, TypeVar
from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class RiskLevel(str, Enum):
    HEALTHY = "healthy"
    WATCH = "watch"
    HIGH = "high"
    CRITICAL = "critical"


class FacilityType(str, Enum):
    HOSPITAL = "hospital"
    CLINIC = "clinic"
    WAREHOUSE = "warehouse"


class FacilityStatus(str, Enum):
    ACTIVE = "active"
    MAINTENANCE = "maintenance"
    INACTIVE = "inactive"


class MedicineCategory(str, Enum):
    ENDOCRINE = "endocrine"
    ANTIBIOTIC = "antibiotic"
    EMERGENCY = "emergency"
    CARDIOVASCULAR = "cardiovascular"
    RESPIRATORY = "respiratory"
    IV_FLUID = "iv_fluid"
    VACCINE = "vaccine"
    ANALGESIC = "analgesic"
    CONSUMABLE = "consumable"


class BatchStatus(str, Enum):
    ACTIVE = "active"
    NEAR_EXPIRY = "near_expiry"
    EXPIRED = "expired"
    DEPLETED = "depleted"
    QUARANTINED = "quarantined"


class TransferStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    IN_TRANSIT = "in_transit"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ProcurementStatus(str, Enum):
    PENDING = "pending"
    RECOMMENDED = "recommended"
    APPROVED = "approved"
    REJECTED = "rejected"
    ORDERED = "ordered"
    RECEIVED = "received"
    CANCELLED = "cancelled"


class AuditAction(str, Enum):
    SEED_EXECUTED = "SEED_EXECUTED"
    INVENTORY_ADJUSTED = "INVENTORY_ADJUSTED"
    STOCK_CONSUMED = "STOCK_CONSUMED"
    BATCH_RECEIVED = "BATCH_RECEIVED"
    TRANSFER_PROPOSED = "TRANSFER_PROPOSED"
    TRANSFER_APPROVED = "TRANSFER_APPROVED"
    TRANSFER_REJECTED = "TRANSFER_REJECTED"
    TRANSFER_CANCELLED = "TRANSFER_CANCELLED"
    TRANSFER_DISPATCHED = "TRANSFER_DISPATCHED"
    TRANSFER_COMPLETED = "TRANSFER_COMPLETED"
    TRANSFER_PARTIAL_RECONCILED = "TRANSFER_PARTIAL_RECONCILED"
    PO_RECOMMENDED = "PO_RECOMMENDED"
    PO_APPROVED = "PO_APPROVED"
    PO_REJECTED = "PO_REJECTED"
    PO_ORDERED = "PO_ORDERED"
    PO_RECEIVED = "PO_RECEIVED"
    PO_CANCELLED = "PO_CANCELLED"
    FORECAST_RUN = "FORECAST_RUN"
    USER_REGISTERED = "USER_REGISTERED"
    USER_APPROVED = "USER_APPROVED"
    USER_REJECTED = "USER_REJECTED"
    USER_DISABLED = "USER_DISABLED"
    MEDICINE_CREATED = "MEDICINE_CREATED"
    MEDICINE_UPDATED = "MEDICINE_UPDATED"
    STOCK_RECEIVED = "STOCK_RECEIVED"
    STOCK_ISSUED = "STOCK_ISSUED"


class Coordinates(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)


class SimulatedBaseModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    is_simulated: bool = True
    data_label: str = Field(default="SIMULATED")


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int = Field(..., ge=0)
    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=1)
    total_pages: int = Field(..., ge=0)


class HealthResponse(BaseModel):
    status: str
    app_name: str
    database_connected: bool
    gemini_configured: bool
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class SeedSummaryResponse(BaseModel):
    status: str
    data_label: str = "SIMULATED"
    dry_run: bool = False
    overwrite_existing: bool = False
    facilities_count: int
    medicines_count: int
    inventory_count: int
    batches_count: int
    consumption_records_count: int
    procurement_orders_count: int
    planned_inserts: dict[str, int] = Field(default_factory=dict)
    existing_records: dict[str, int] = Field(default_factory=dict)
    skipped_existing: dict[str, int] = Field(default_factory=dict)
    overwritten_records: dict[str, int] = Field(default_factory=dict)
    conflicts: list[str] = Field(default_factory=list)
    scenarios_seeded: list[str]
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
