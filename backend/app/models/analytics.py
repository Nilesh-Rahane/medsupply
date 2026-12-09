"""Inventory and consumption analytics Pydantic v2 schemas."""

from datetime import date
from typing import Optional
from pydantic import BaseModel, Field

from app.models.common import RiskLevel
from app.models.inventory import InventoryEnrichedItem


class StockStatusDistribution(BaseModel):
    critical: int = Field(..., ge=0)
    high: int = Field(..., ge=0)
    watch: int = Field(..., ge=0)
    healthy: int = Field(..., ge=0)


class FacilityStockSummary(BaseModel):
    facility_id: str
    facility_code: str
    facility_name: str
    region: str
    facility_type: str
    total_medicines: int = Field(..., ge=0)
    total_on_hand: int = Field(..., ge=0)
    total_reserved: int = Field(..., ge=0)
    total_available: int = Field(..., ge=0)
    critical_count: int = Field(..., ge=0)
    high_risk_count: int = Field(..., ge=0)
    watch_count: int = Field(..., ge=0)
    healthy_count: int = Field(..., ge=0)


class MedicineStockSummary(BaseModel):
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    category: str
    is_critical: bool
    facilities_count: int = Field(..., ge=0)
    total_on_hand: int = Field(..., ge=0)
    total_reserved: int = Field(..., ge=0)
    total_available: int = Field(..., ge=0)
    avg_daily_consumption_network: float = Field(..., ge=0.0)
    estimated_network_days_remaining: Optional[float] = Field(default=None, ge=0.0)
    critical_facilities_count: int = Field(..., ge=0)
    attention_facilities_count: int = Field(..., ge=0)
    healthy_facilities_count: int = Field(..., ge=0)


class MedicineAnalyticsDetailResponse(BaseModel):
    summary: MedicineStockSummary
    facility_positions: list[InventoryEnrichedItem]
    indicator_type: str = "calculated_risk_indicator"
    methodology_note: str = "Stock statuses are calculated deterministic risk indicators based on historical consumption, not validated operational forecasts."
    data_label: str = "SIMULATED"


class ConsumptionTrendPoint(BaseModel):
    date: date
    total_units_consumed: float = Field(..., ge=0.0)
    records_count: int = Field(..., ge=0)


class TopConsumedMedicine(BaseModel):
    medicine_id: str
    medicine_sku: str
    medicine_name: str
    category: str
    total_units_consumed: float = Field(..., ge=0.0)
    avg_daily_consumption: float = Field(..., ge=0.0)


class ConsumptionAnalyticsResponse(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    total_units_consumed: float = Field(..., ge=0.0)
    average_daily_network_consumption: float = Field(..., ge=0.0)
    trends: list[ConsumptionTrendPoint]
    top_medicines: list[TopConsumedMedicine]
    data_label: str = "SIMULATED"


class AnalyticsOverviewResponse(BaseModel):
    total_medicines_tracked: int = Field(..., ge=0)
    total_inventory_units: int = Field(..., ge=0)
    total_available_units: int = Field(..., ge=0)
    total_reserved_units: int = Field(..., ge=0)
    total_facilities: int = Field(..., ge=0)
    total_inventory_records: int = Field(..., ge=0)
    medicines_with_critical_stock: int = Field(..., ge=0)
    medicines_requiring_attention: int = Field(..., ge=0)
    medicines_with_healthy_stock: int = Field(..., ge=0)
    status_distribution: StockStatusDistribution
    critical_facilities: list[FacilityStockSummary]
    facility_summaries: list[FacilityStockSummary]
    medicine_summaries: list[MedicineStockSummary]
    thresholds_days: dict[str, float]
    indicator_type: str = "calculated_risk_indicator"
    methodology_note: str = "Calculated risk indicators are derived deterministically from simulated inventory and historical consumption; they are distinct from ML forecasts."
    data_label: str = "SIMULATED"


class FacilityAnalyticsDetailResponse(BaseModel):
    summary: FacilityStockSummary
    items: list[InventoryEnrichedItem]
    indicator_type: str = "calculated_risk_indicator"
    data_label: str = "SIMULATED"
