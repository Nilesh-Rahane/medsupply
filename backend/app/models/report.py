"""Reports, analytics, workflow audit log, and inventory movement Pydantic v2 schemas."""

from datetime import datetime, timezone
from typing import Any, Optional
from pydantic import BaseModel, Field

from app.models.common import AuditAction


class AuditLogCreate(BaseModel):
    actor: str = Field(default="system", min_length=1, max_length=80)
    action: AuditAction
    entity_type: str = Field(..., min_length=1, max_length=64)
    entity_id: str = Field(..., min_length=1, max_length=128)
    before_state: Optional[dict[str, Any]] = None
    after_state: Optional[dict[str, Any]] = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AuditLogResponse(AuditLogCreate):
    id: str = Field(..., min_length=1)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class WorkflowAuditLogResponse(BaseModel):
    id: str = Field(..., min_length=1)
    entity_type: str
    entity_id: str
    action: str
    previous_status: Optional[str] = None
    new_status: Optional[str] = None
    actor_id: str
    actor_role: str
    timestamp: datetime
    reason: Optional[str] = None
    idempotency_key: Optional[str] = None
    data_label: str = "SIMULATED"
    details: dict[str, Any] = Field(default_factory=dict)


class InventoryMovementResponse(BaseModel):
    id: str = Field(..., min_length=1)
    facility_id: str
    medicine_id: str
    batch_id: Optional[str] = None
    batch_number: Optional[str] = None
    movement_type: str
    quantity_delta: int
    before_on_hand: int = Field(..., ge=0)
    after_on_hand: int = Field(..., ge=0)
    entity_type: str
    entity_id: str
    execution_reference: Optional[str] = None
    actor_id: str
    created_at: datetime
    data_label: str = "SIMULATED"
