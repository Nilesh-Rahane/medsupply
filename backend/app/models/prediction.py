"""Stockout prediction and ML forecasting Pydantic v2 schemas."""

from datetime import date, datetime, timezone
from typing import Any, Optional
from pydantic import BaseModel, Field, field_validator

from app.models.common import RiskLevel, SimulatedBaseModel


class ForecastPoint(BaseModel):
    date: date
    predicted_units: float = Field(..., ge=0.0)
    lower_bound: float = Field(..., ge=0.0)
    upper_bound: float = Field(..., ge=0.0)


class ConfidenceAssessment(BaseModel):
    confidence_category: str
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    is_calibrated_probability: bool = False
    reliability_label: str = "Estimated Model Reliability Indicator (uncalibrated)"
    data_quality_indicators: dict[str, Any] = Field(default_factory=dict)
    uncertainty_explanation: str


class PredictionRunRequest(BaseModel):
    facility_id: Optional[str] = None
    medicine_id: Optional[str] = None
    horizons: list[int] = Field(default=[7, 14, 30])
    force_retrain: bool = False

    @field_validator("horizons")
    @classmethod
    def validate_horizons(cls, value: list[int]) -> list[int]:
        if not value:
            raise ValueError("horizons must contain at least one integer horizon")
        cleaned = sorted(set(value))
        for h in cleaned:
            if h < 1 or h > 90:
                raise ValueError("each forecast horizon must be between 1 and 90 days")
        return cleaned


class PredictionResultBase(SimulatedBaseModel):
    run_id: str = Field(..., min_length=1)
    run_date: date
    facility_id: str = Field(..., min_length=1)
    facility_code: str = Field(default="")
    facility_name: str = Field(default="")
    medicine_id: str = Field(..., min_length=1)
    medicine_sku: str = Field(default="")
    medicine_name: str = Field(default="")
    unit: str = Field(default="units")
    available_stock: int = Field(..., ge=0)
    safety_stock: int = Field(..., ge=0)
    lead_time_days: int = Field(..., ge=1)
    eligible_incoming_stock: int = Field(default=0, ge=0)
    expected_stock_after_lead_time: float = Field(default=0.0)
    avg_daily_consumption: float = Field(..., ge=0.0)
    predicted_daily_demand: float = Field(..., ge=0.0)
    total_predicted_demand: float = Field(..., ge=0.0)
    forecast_horizon_days: int = Field(default=14, ge=1, le=90)
    forecast_series: list[ForecastPoint] = Field(default_factory=list)
    days_of_inventory_remaining: Optional[float] = Field(default=None, ge=0.0)
    risk_score: float = Field(..., ge=0.0, le=100.0)
    risk_level: RiskLevel
    stockout_risk: bool = False
    safety_stock_breach: bool = False
    procurement_lead_time_risk: bool = False
    model_name: str = Field(default="moving_average")
    model_version: str = Field(default="1.0.0")
    evaluation_metrics: dict[str, float] = Field(default_factory=dict)
    all_model_comparison: dict[str, Any] = Field(default_factory=dict)
    split_summary: dict[str, Any] = Field(default_factory=dict)
    confidence: str = Field(default="MEDIUM")
    confidence_details: Optional[ConfidenceAssessment] = None
    explanation: str = Field(default="")
    recommended_action: str = Field(default="")
    drivers: list[str] = Field(default_factory=list)
    is_latest: bool = True
    idempotency_key: Optional[str] = None
    actor_id: Optional[str] = None
    actor_role: Optional[str] = None


class PredictionResultCreate(PredictionResultBase):
    pass


class PredictionResultResponse(PredictionResultBase):
    id: str = Field(..., min_length=1)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PredictionRunResponse(BaseModel):
    run_id: str
    run_date: date
    pairs_evaluated: int = Field(..., ge=0)
    predictions_persisted: int = Field(..., ge=0)
    horizons: list[int]
    model_selection_summary: dict[str, int]
    average_validation_metrics: dict[str, float]
    data_label: str = "SIMULATED"


class PredictionOverviewResponse(BaseModel):
    horizon_days: int
    total_predictions: int = Field(..., ge=0)
    critical_count: int = Field(..., ge=0)
    high_count: int = Field(..., ge=0)
    watch_count: int = Field(..., ge=0)
    healthy_count: int = Field(..., ge=0)
    safety_stock_breach_count: int = Field(..., ge=0)
    lead_time_risk_count: int = Field(..., ge=0)
    model_counts: dict[str, int]
    average_confidence_score: float = Field(..., ge=0.0, le=1.0)
    top_critical_predictions: list[PredictionResultResponse]
    disclaimer: str = "Simulated ML demand forecasts and stockout risk estimates; not a guaranteed event or clinical decision."
    data_label: str = "SIMULATED"


class MultiHorizonForecastResponse(BaseModel):
    facility_id: str
    facility_name: str
    medicine_id: str
    medicine_name: str
    model_name: str
    model_version: str
    evaluation_metrics: dict[str, float]
    all_model_comparison: dict[str, Any]
    forecasts_by_horizon: dict[str, PredictionResultResponse]
    data_label: str = "SIMULATED"


class ModelPerformanceResponse(BaseModel):
    total_models: int = Field(..., ge=0)
    model_selection_counts: dict[str, int]
    average_validation_metrics: dict[str, float]
    average_test_metrics: dict[str, float]
    models: list[dict[str, Any]]
    data_label: str = "SIMULATED"
