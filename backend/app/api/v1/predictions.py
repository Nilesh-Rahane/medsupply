"""Predictive stockout intelligence endpoints with RBAC, facility scoping, and idempotency."""

from datetime import date
import re
from typing import Optional
from fastapi import APIRouter, Body, Depends, Header, Query

from app.core.auth import AuthenticatedPrincipal, UserRole, get_current_principal, require_roles
from app.core.database import db_manager
from app.core.exceptions import ValidationDomainError
from app.core.rate_limiter import check_rate_limit
from app.models.common import PaginatedResponse, RiskLevel
from app.models.prediction import (
    ModelPerformanceResponse,
    MultiHorizonForecastResponse,
    PredictionOverviewResponse,
    PredictionResultResponse,
    PredictionRunRequest,
    PredictionRunResponse,
)
from app.services.stockout_service import StockoutService

router = APIRouter()

_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")


def _validate_idempotency_key(idempotency_key: str) -> str:
    cleaned = (idempotency_key or "").strip()
    if not _IDEMPOTENCY_RE.match(cleaned):
        raise ValidationDomainError(
            "Idempotency-Key header must be 8-128 characters using [A-Za-z0-9_.:-]."
        )
    return cleaned


@router.post("/run", response_model=PredictionRunResponse)
def run_stockout_predictions(
    payload: Optional[PredictionRunRequest] = Body(default=None),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    principal: AuthenticatedPrincipal = Depends(require_roles(UserRole.ADMIN)),
) -> PredictionRunResponse:
    """Train/select forecasting models and atomically persist multi-horizon stockout predictions."""
    check_rate_limit("prediction_run", principal.actor_id)
    validated_key = _validate_idempotency_key(idempotency_key)
    db = db_manager.get_db()
    return StockoutService(db).run_predictions(
        request=payload,
        actor=principal.actor_id,
        actor_role=principal.role.value,
        idempotency_key=validated_key,
    )


@router.get("/overview", response_model=PredictionOverviewResponse)
def get_predictions_overview(
    horizon_days: int = Query(default=14, ge=1, le=90),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PredictionOverviewResponse:
    """Return aggregated risk distribution and top critical stockout predictions."""
    db = db_manager.get_db()
    return StockoutService(db).get_overview(horizon_days=horizon_days, principal=principal)


@router.get("/model-performance", response_model=ModelPerformanceResponse)
def get_model_performance(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> ModelPerformanceResponse:
    """Return chronological validation/test metrics (MAE, RMSE, WAPE) and model selection summary."""
    db = db_manager.get_db()
    return StockoutService(db).get_model_performance(principal=principal)


@router.get("/facility/{facility_id}", response_model=PaginatedResponse[PredictionResultResponse])
def list_facility_predictions(
    facility_id: str,
    horizon_days: Optional[int] = Query(default=14, ge=1, le=90),
    risk_level: Optional[RiskLevel] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[PredictionResultResponse]:
    """List stockout predictions for a specific facility."""
    db = db_manager.get_db()
    return StockoutService(db).list_predictions(
        facility_id=facility_id,
        risk_level=risk_level,
        horizon_days=horizon_days,
        principal=principal,
        page=page,
        page_size=page_size,
    )


@router.get("/medicine/{medicine_id}", response_model=PaginatedResponse[PredictionResultResponse])
def list_medicine_predictions(
    medicine_id: str,
    horizon_days: Optional[int] = Query(default=14, ge=1, le=90),
    risk_level: Optional[RiskLevel] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[PredictionResultResponse]:
    """List stockout predictions for a specific medicine across authorized facilities."""
    db = db_manager.get_db()
    return StockoutService(db).list_predictions(
        medicine_id=medicine_id,
        risk_level=risk_level,
        horizon_days=horizon_days,
        principal=principal,
        page=page,
        page_size=page_size,
    )


@router.get("/forecast/{facility_id}/{medicine_id}", response_model=MultiHorizonForecastResponse)
def get_pair_forecast(
    facility_id: str,
    medicine_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> MultiHorizonForecastResponse:
    """Return 7-, 14-, and 30-day forecasts and evaluation metrics for a facility-medicine pair."""
    db = db_manager.get_db()
    return StockoutService(db).get_pair_forecast(
        facility_id=facility_id,
        medicine_id=medicine_id,
        principal=principal,
    )


@router.get("", response_model=PaginatedResponse[PredictionResultResponse])
def list_predictions(
    facility_id: Optional[str] = Query(default=None),
    medicine_id: Optional[str] = Query(default=None),
    risk_level: Optional[RiskLevel] = Query(default=None),
    horizon_days: Optional[int] = Query(default=None, ge=1, le=90),
    start_date: Optional[date] = Query(default=None),
    end_date: Optional[date] = Query(default=None),
    only_latest: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PaginatedResponse[PredictionResultResponse]:
    """List stockout predictions with filtering, horizon selection, date filters, and pagination."""
    db = db_manager.get_db()
    return StockoutService(db).list_predictions(
        facility_id=facility_id,
        medicine_id=medicine_id,
        risk_level=risk_level,
        horizon_days=horizon_days,
        start_date=start_date,
        end_date=end_date,
        only_latest=only_latest,
        principal=principal,
        page=page,
        page_size=page_size,
    )


@router.get("/{prediction_id}", response_model=PredictionResultResponse)
def get_prediction_detail(
    prediction_id: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> PredictionResultResponse:
    """Retrieve a single persisted stockout prediction by ID."""
    db = db_manager.get_db()
    return StockoutService(db).get_prediction_by_id(prediction_id, principal=principal)
