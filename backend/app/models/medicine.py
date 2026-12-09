"""Medicine catalog Pydantic v2 schemas."""

from datetime import datetime, timezone
from typing import Optional
from pydantic import Field

from app.models.common import MedicineCategory, SimulatedBaseModel


class MedicineBase(SimulatedBaseModel):
    sku: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=120)
    generic_name: str = Field(..., min_length=2, max_length=120)
    category: MedicineCategory
    unit: str = Field(..., min_length=1, max_length=32)
    is_critical: bool = False
    requires_cold_chain: bool = False
    unit_cost: float = Field(..., gt=0.0)
    default_lead_time_days: int = Field(..., ge=1, le=180)
    shelf_life_days: int = Field(..., ge=1, le=3650)


class MedicineCreate(MedicineBase):
    pass


class MedicineResponse(MedicineBase):
    id: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: Optional[datetime] = None
