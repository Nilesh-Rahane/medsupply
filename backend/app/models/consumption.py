"""Consumption history Pydantic v2 schemas."""

from datetime import date
from pydantic import Field

from app.models.common import SimulatedBaseModel


class ConsumptionHistoryBase(SimulatedBaseModel):
    facility_id: str = Field(..., min_length=1)
    medicine_id: str = Field(..., min_length=1)
    date: date
    units_consumed: float = Field(..., ge=0.0)
    stockout_occurred: bool = False
    day_of_week: int = Field(..., ge=0, le=6)
    seasonal_index: float = Field(default=1.0, gt=0.0)


class ConsumptionHistoryCreate(ConsumptionHistoryBase):
    pass


class ConsumptionHistoryResponse(ConsumptionHistoryBase):
    id: str = Field(..., min_length=1)
