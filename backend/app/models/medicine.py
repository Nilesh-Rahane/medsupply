"""Medicine catalog Pydantic v2 schemas."""

from datetime import datetime, timezone
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.common import MedicineCategory, SimulatedBaseModel


class MedicineBase(SimulatedBaseModel):
    sku: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=120)
    generic_name: str = Field(..., min_length=2, max_length=120)
    category: MedicineCategory
    unit: str = Field(..., min_length=1, max_length=32)
    dosage_form: Optional[str] = Field(default=None, max_length=64)
    strength: Optional[str] = Field(default=None, max_length=64)
    manufacturer: Optional[str] = Field(default=None, max_length=120)
    safety_stock: int = Field(default=0, ge=0)
    reorder_threshold: int = Field(default=0, ge=0)
    description: Optional[str] = Field(default=None, max_length=500)
    is_critical: bool = False
    requires_cold_chain: bool = False
    unit_cost: float = Field(..., gt=0.0)
    default_lead_time_days: int = Field(..., ge=1, le=180)
    shelf_life_days: int = Field(..., ge=1, le=3650)


class MedicineCreate(MedicineBase):
    pass


class MedicineCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    sku: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=120)
    generic_name: str = Field(..., min_length=2, max_length=120)
    category: MedicineCategory
    unit: str = Field(..., min_length=1, max_length=32)
    dosage_form: Optional[str] = Field(default=None, max_length=64)
    strength: Optional[str] = Field(default=None, max_length=64)
    manufacturer: Optional[str] = Field(default=None, max_length=120)
    safety_stock: int = Field(default=0, ge=0)
    reorder_threshold: int = Field(default=0, ge=0)
    description: Optional[str] = Field(default=None, max_length=500)
    is_critical: bool = False
    requires_cold_chain: bool = False
    unit_cost: float = Field(default=1.0, gt=0.0)
    default_lead_time_days: int = Field(default=7, ge=1, le=180)
    shelf_life_days: int = Field(default=365, ge=1, le=3650)

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if len(cleaned) < 2:
            raise ValueError("Medicine SKU/code must be at least 2 characters.")
        return cleaned


class MedicineUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    sku: Optional[str] = Field(default=None, min_length=2, max_length=32)
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    generic_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    category: Optional[MedicineCategory] = None
    unit: Optional[str] = Field(default=None, min_length=1, max_length=32)
    dosage_form: Optional[str] = Field(default=None, max_length=64)
    strength: Optional[str] = Field(default=None, max_length=64)
    manufacturer: Optional[str] = Field(default=None, max_length=120)
    safety_stock: Optional[int] = Field(default=None, ge=0)
    reorder_threshold: Optional[int] = Field(default=None, ge=0)
    description: Optional[str] = Field(default=None, max_length=500)
    is_critical: Optional[bool] = None
    requires_cold_chain: Optional[bool] = None
    unit_cost: Optional[float] = Field(default=None, gt=0.0)
    default_lead_time_days: Optional[int] = Field(default=None, ge=1, le=180)
    shelf_life_days: Optional[int] = Field(default=None, ge=1, le=3650)

    @field_validator("sku")
    @classmethod
    def normalize_sku(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        return v.strip().upper()


class MedicineResponse(MedicineBase):
    id: str = Field(..., min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: Optional[datetime] = None
