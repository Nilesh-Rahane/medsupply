"""Facility Pydantic v2 schemas."""

from datetime import datetime, timezone
from typing import Optional
from pydantic import Field

from app.models.common import Coordinates, FacilityStatus, FacilityType, SimulatedBaseModel


class FacilityBase(SimulatedBaseModel):
    code: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=120)
    type: FacilityType
    region: str = Field(..., min_length=2, max_length=80)
    coordinates: Coordinates
    storage_capacity_units: int = Field(..., gt=0)
    cold_chain_capable: bool = True
    status: FacilityStatus = FacilityStatus.ACTIVE


class FacilityCreate(FacilityBase):
    pass


class FacilityResponse(FacilityBase):
    id: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: Optional[datetime] = None
