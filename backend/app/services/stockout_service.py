"""Predictive stockout intelligence orchestration service."""

from collections import Counter
from datetime import date, datetime, timedelta, timezone
import hashlib
import logging
import math
import threading
from typing import Any, Optional
import uuid
from pymongo.database import Database

from app.core.auth import AuthenticatedPrincipal, UserRole, assert_facility_access
from app.core.config import get_settings
from app.core.exceptions import AuthorizationError, NotFoundError, ValidationDomainError
from app.core.transactions import run_in_transaction
from app.ml.config import MLConfig
from app.ml.confidence import assess_prediction_confidence
from app.ml.explanations import build_stockout_explanation
from app.ml.forecasting import DemandForecastingEngine
from app.ml.model_registry import ModelRegistry
from app.ml.preprocessing import preprocess_consumption_series
from app.ml.stockout_predictor import StockoutPredictor
from app.models.common import AuditAction, PaginatedResponse, RiskLevel
from app.models.prediction import (
    ConfidenceAssessment,
    ModelPerformanceResponse,
    MultiHorizonForecastResponse,
    PredictionOverviewResponse,
    PredictionResultCreate,
    PredictionResultResponse,
    PredictionRunRequest,
    PredictionRunResponse,
)
from app.repositories.consumption_repository import ConsumptionRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.idempotency_repository import IdempotencyRepository, hash_request_payload
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.prediction_repository import PredictionRepository
from app.repositories.procurement_repository import ProcurementRepository
from app.services.audit_service import AuditService
from app.services.expiry_service import parse_utc_date
from app.services.inventory_service import InventoryService

logger = logging.getLogger(__name__)

_DEFAULT_REGISTRY = ModelRegistry(persist_to_disk=True)
_PRED_IDEMPOTENCY_LOCK = threading.Lock()


class StockoutService:
    """Orchestrates ML demand forecasting, stockout risk scoring, and persistence."""

    def __init__(
        self,
        db: Database,
        registry: Optional[ModelRegistry] = None,
        ml_config: Optional[MLConfig] = None,
        reference_date: Optional[date] = None,
    ) -> None:
        self.db = db
        settings = get_settings()
        self.ml_config = ml_config or MLConfig()
        self.registry = registry or _DEFAULT_REGISTRY
        self.reference_date = reference_date or datetime.now(timezone.utc).date()

        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.consumption_repo = ConsumptionRepository(db)
        self.procurement_repo = ProcurementRepository(db)
        self.prediction_repo = PredictionRepository(db)
        self.idempotency_repo = IdempotencyRepository(db)
        self.audit_service = AuditService(db)

        self.forecaster = DemandForecastingEngine(self.ml_config)
        self.predictor = StockoutPredictor(
            critical_days=settings.stock_critical_days,
            high_days=settings.stock_high_days,
            watch_days=settings.stock_watch_days,
        )

    def run_predictions(
        self,
        request: Optional[PredictionRunRequest] = None,
        actor: str = "system",
        actor_role: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> PredictionRunResponse:
        """Train/reuse demand models and persist multi-horizon stockout predictions atomically."""
        req = request or PredictionRunRequest()
        entity_scope = req.facility_id or "network"
        request_hash = hash_request_payload(req.model_dump(mode="json"))
        idem_hash = (
            hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]
            if idempotency_key
            else None
        )
        if idempotency_key:
            cached = self.idempotency_repo.check_existing(
                operation="prediction_run",
                idempotency_key=idempotency_key,
                entity_id=entity_scope,
                request_hash=request_hash,
            )
            if cached is not None:
                return PredictionRunResponse(**cached)

        if req.facility_id and not self.facility_repo.get_by_id(req.facility_id):
            raise NotFoundError(f"Facility '{req.facility_id}' not found")
        if req.medicine_id and not self.medicine_repo.get_by_id(req.medicine_id):
            raise NotFoundError(f"Medicine '{req.medicine_id}' not found")

        facilities_map = {f["id"]: f for f in self.facility_repo.list_all(limit=500)}
        medicines_map = {m["id"]: m for m in self.medicine_repo.list_all(limit=500)}
        inv_docs = self.inventory_repo.list_all_matching(
            facility_id=req.facility_id,
            medicine_id=req.medicine_id,
        )
        grouped_history = self.consumption_repo.get_all_history_grouped(
            facility_id=req.facility_id,
            medicine_id=req.medicine_id,
            days=365,
        )
        incoming_map = self.procurement_repo.get_incoming_stock_map(
            reference_date=self.reference_date.isoformat()
        )

        run_id = f"RUN-{self.reference_date.isoformat()}-{uuid.uuid4().hex[:8]}"
        pending_payloads: list[dict[str, Any]] = []
        pairs_evaluated = 0
        model_counter: Counter[str] = Counter()
        val_maes: list[float] = []
        val_rmses: list[float] = []
        val_wapes: list[float] = []

        for inv in inv_docs:
            fac_id = inv["facility_id"]
            med_id = inv["medicine_id"]
            fac = facilities_map.get(fac_id)
            med = medicines_map.get(med_id)
            if not fac or not med:
                continue

            pairs_evaluated += 1
            on_hand = int(inv["quantity_on_hand"])
            reserved = int(inv.get("quantity_reserved", 0))
            available = InventoryService.calculate_available_stock(on_hand, reserved)
            safety_stock = int(inv["safety_stock"])
            lead_time_days = int(inv["lead_time_days"])

            raw_history = grouped_history.get((fac_id, med_id), [])
            series_df, data_quality = preprocess_consumption_series(raw_history)
            hist_avg = (
                round(float(series_df["units_consumed"].tail(30).mean()), 2)
                if not series_df.empty
                else 0.0
            )

            inv_context = {
                "available_stock": float(available),
                "reserved_quantity": float(reserved),
                "avg_daily_consumption": hist_avg,
                "safety_stock": float(safety_stock),
                "lead_time_days": float(lead_time_days),
            }

            bundle = None if req.force_retrain else self.registry.get(fac_id, med_id)
            if bundle is None:
                bundle = self.forecaster.train_and_select(series_df, inventory_context=inv_context)
                self.registry.save(fac_id, med_id, bundle)

            model_counter[bundle.selected_model_name] += 1
            if not bundle.fallback_used:
                val_maes.append(float(bundle.validation_metrics.get("mae", 0.0)))
                val_rmses.append(float(bundle.validation_metrics.get("rmse", 0.0)))
                val_wapes.append(float(bundle.validation_metrics.get("wape", 0.0)))

            # Reliably dated incoming procurement arriving within lead time
            po_cutoff = self.reference_date + timedelta(days=lead_time_days)
            eligible_incoming = 0
            for po in incoming_map.get((fac_id, med_id), []):
                exp_delivery = parse_utc_date(po["expected_delivery_date"])
                if self.reference_date <= exp_delivery <= po_cutoff:
                    qty = po.get("approved_qty") if po.get("approved_qty") is not None else po.get("recommended_qty", 0)
                    eligible_incoming += max(0, int(qty))

            for horizon in req.horizons:
                forecast_points = self.forecaster.generate_forecast(
                    bundle=bundle,
                    series_df=series_df,
                    horizon_days=horizon,
                    start_date=self.reference_date + timedelta(days=1),
                )
                total_demand = round(sum(p["predicted_units"] for p in forecast_points), 2)
                predicted_daily = round(total_demand / horizon, 2) if horizon > 0 else 0.0

                stockout_eval = self.predictor.evaluate(
                    available_stock=available,
                    predicted_daily_demand=predicted_daily,
                    historical_avg_consumption=hist_avg,
                    safety_stock=safety_stock,
                    lead_time_days=lead_time_days,
                    eligible_incoming_stock=eligible_incoming,
                    is_critical_medicine=bool(med["is_critical"]),
                )

                conf_info = assess_prediction_confidence(
                    series_df=series_df,
                    data_quality=data_quality,
                    validation_metrics=bundle.validation_metrics,
                    horizon_days=horizon,
                    fallback_used=bundle.fallback_used,
                )

                narrative, drivers, action = build_stockout_explanation(
                    facility_name=fac["name"],
                    medicine_name=med["name"],
                    unit=med["unit"],
                    available_stock=available,
                    historical_avg_consumption=hist_avg,
                    predicted_daily_demand=predicted_daily,
                    estimated_stockout_days=stockout_eval["estimated_stockout_days"],
                    safety_stock=safety_stock,
                    lead_time_days=lead_time_days,
                    eligible_incoming_stock=eligible_incoming,
                    risk_level=stockout_eval["risk_level"],
                    safety_stock_breach=stockout_eval["safety_stock_breach"],
                    procurement_lead_time_risk=stockout_eval["procurement_lead_time_risk"],
                )

                payload = PredictionResultCreate(
                    run_id=run_id,
                    run_date=self.reference_date,
                    facility_id=fac_id,
                    facility_code=fac["code"],
                    facility_name=fac["name"],
                    medicine_id=med_id,
                    medicine_sku=med["sku"],
                    medicine_name=med["name"],
                    unit=med["unit"],
                    available_stock=available,
                    safety_stock=safety_stock,
                    lead_time_days=lead_time_days,
                    eligible_incoming_stock=eligible_incoming,
                    expected_stock_after_lead_time=stockout_eval["expected_stock_after_lead_time"],
                    avg_daily_consumption=hist_avg,
                    predicted_daily_demand=predicted_daily,
                    total_predicted_demand=total_demand,
                    forecast_horizon_days=horizon,
                    forecast_series=forecast_points,
                    days_of_inventory_remaining=stockout_eval["estimated_stockout_days"],
                    risk_score=stockout_eval["risk_score"],
                    risk_level=stockout_eval["risk_level"],
                    stockout_risk=stockout_eval["stockout_risk"],
                    safety_stock_breach=stockout_eval["safety_stock_breach"],
                    procurement_lead_time_risk=stockout_eval["procurement_lead_time_risk"],
                    model_name=bundle.selected_model_name,
                    model_version=bundle.model_version,
                    evaluation_metrics=bundle.validation_metrics,
                    all_model_comparison=bundle.all_model_comparison,
                    split_summary=bundle.split_summary,
                    confidence=conf_info["confidence_category"],
                    confidence_details=ConfidenceAssessment(**conf_info),
                    explanation=narrative,
                    recommended_action=action,
                    drivers=drivers,
                    is_latest=True,
                    idempotency_key=idem_hash,
                    actor_id=actor,
                    actor_role=actor_role,
                )
                pending_payloads.append(payload.model_dump())

        avg_metrics = {
            "mae": round(sum(val_maes) / len(val_maes), 4) if val_maes else 0.0,
            "rmse": round(sum(val_rmses) / len(val_rmses), 4) if val_rmses else 0.0,
            "wape": round(sum(val_wapes) / len(val_wapes), 4) if val_wapes else 0.0,
        }

        def _persist(session: Any) -> PredictionRunResponse:
            if idempotency_key:
                cached_tx = self.idempotency_repo.check_existing(
                    operation="prediction_run",
                    idempotency_key=idempotency_key,
                    entity_id=entity_scope,
                    request_hash=request_hash,
                    session=session,
                )
                if cached_tx is not None:
                    return PredictionRunResponse(**cached_tx)

            persisted_count = 0
            for item_payload in pending_payloads:
                self.prediction_repo.upsert_run_prediction(item_payload, session=session)
                persisted_count += 1

            response = PredictionRunResponse(
                run_id=run_id,
                run_date=self.reference_date,
                pairs_evaluated=pairs_evaluated,
                predictions_persisted=persisted_count,
                horizons=req.horizons,
                model_selection_summary=dict(model_counter),
                average_validation_metrics=avg_metrics,
            )
            if idempotency_key:
                self.idempotency_repo.save_completed(
                    operation="prediction_run",
                    idempotency_key=idempotency_key,
                    entity_id=entity_scope,
                    request_hash=request_hash,
                    response_payload=response.model_dump(mode="json"),
                    session=session,
                )
            self.audit_service.record_action(
                actor=actor,
                action=AuditAction.FORECAST_RUN,
                entity_type="prediction_run",
                entity_id=run_id,
                after_state={
                    "pairs_evaluated": pairs_evaluated,
                    "predictions_persisted": persisted_count,
                    "horizons": req.horizons,
                    "model_selection_summary": dict(model_counter),
                },
                metadata={
                    "average_validation_metrics": avg_metrics,
                    "actor_role": actor_role,
                    "facility_scope": entity_scope,
                    "idempotency_key_hash": idem_hash,
                },
                session=session,
            )
            return response

        if idempotency_key:
            with _PRED_IDEMPOTENCY_LOCK:
                cached_locked = self.idempotency_repo.check_existing(
                    operation="prediction_run",
                    idempotency_key=idempotency_key,
                    entity_id=entity_scope,
                    request_hash=request_hash,
                )
                if cached_locked is not None:
                    return PredictionRunResponse(**cached_locked)
                result = run_in_transaction(self.db, _persist)
        else:
            result = run_in_transaction(self.db, _persist)
        logger.info(
            "Prediction run %s completed: %d pairs, %d predictions persisted",
            result.run_id,
            result.pairs_evaluated,
            result.predictions_persisted,
        )
        return result

    @staticmethod
    def _resolve_allowed_facilities(
        principal: Optional[AuthenticatedPrincipal],
        facility_id: Optional[str] = None,
        action_label: str = "view predictions",
    ) -> Optional[list[str]]:
        if principal is None or principal.role == UserRole.ADMIN:
            return None
        if facility_id:
            assert_facility_access(principal, [facility_id], action_label)
            return [facility_id]
        if not principal.allowed_facility_ids:
            raise AuthorizationError(
                f"Principal '{principal.actor_id}' ({principal.role.value}) is not assigned to any authorized facility."
            )
        return list(principal.allowed_facility_ids)

    def list_predictions(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        risk_level: Optional[RiskLevel] = None,
        horizon_days: Optional[int] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        only_latest: bool = True,
        principal: Optional[AuthenticatedPrincipal] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> PaginatedResponse[PredictionResultResponse]:
        if start_date and end_date and start_date > end_date:
            raise ValidationDomainError("start_date cannot be after end_date.")
        allowed_facilities = self._resolve_allowed_facilities(principal, facility_id=facility_id)
        if facility_id and not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if medicine_id and not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        docs, total = self.prediction_repo.list_predictions(
            facility_id=facility_id,
            medicine_id=medicine_id,
            risk_level=risk_level.value if risk_level else None,
            horizon_days=horizon_days,
            start_date=start_date,
            end_date=end_date,
            only_latest=only_latest,
            allowed_facility_ids=allowed_facilities,
            page=page,
            page_size=page_size,
        )
        items = [PredictionResultResponse(**d) for d in docs]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[PredictionResultResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_prediction_by_id(
        self,
        prediction_id: str,
        principal: Optional[AuthenticatedPrincipal] = None,
    ) -> PredictionResultResponse:
        doc = self.prediction_repo.get_by_id(prediction_id)
        if not doc:
            raise NotFoundError(f"Prediction '{prediction_id}' not found")
        if principal is not None:
            assert_facility_access(principal, [doc["facility_id"]], "view prediction details")
        return PredictionResultResponse(**doc)

    def get_overview(
        self,
        horizon_days: int = 14,
        principal: Optional[AuthenticatedPrincipal] = None,
    ) -> PredictionOverviewResponse:
        allowed_facilities = self._resolve_allowed_facilities(principal)
        docs, _ = self.prediction_repo.list_predictions(
            horizon_days=horizon_days,
            only_latest=True,
            allowed_facility_ids=allowed_facilities,
            page=1,
            page_size=1000,
        )
        preds = [PredictionResultResponse(**d) for d in docs]
        model_counts = Counter(p.model_name for p in preds)
        conf_scores = [
            p.confidence_details.confidence_score
            for p in preds
            if p.confidence_details is not None
        ]
        avg_conf = round(sum(conf_scores) / len(conf_scores), 4) if conf_scores else 0.0

        return PredictionOverviewResponse(
            horizon_days=horizon_days,
            total_predictions=len(preds),
            critical_count=sum(1 for p in preds if p.risk_level == RiskLevel.CRITICAL),
            high_count=sum(1 for p in preds if p.risk_level == RiskLevel.HIGH),
            watch_count=sum(1 for p in preds if p.risk_level == RiskLevel.WATCH),
            healthy_count=sum(1 for p in preds if p.risk_level == RiskLevel.HEALTHY),
            safety_stock_breach_count=sum(1 for p in preds if p.safety_stock_breach),
            lead_time_risk_count=sum(1 for p in preds if p.procurement_lead_time_risk),
            model_counts=dict(model_counts),
            average_confidence_score=avg_conf,
            top_critical_predictions=preds[:10],
        )

    def get_pair_forecast(
        self,
        facility_id: str,
        medicine_id: str,
        principal: Optional[AuthenticatedPrincipal] = None,
    ) -> MultiHorizonForecastResponse:
        if principal is not None:
            assert_facility_access(principal, [facility_id], "view pair forecast")
        fac = self.facility_repo.get_by_id(facility_id)
        if not fac:
            raise NotFoundError(f"Facility '{facility_id}' not found")
        med = self.medicine_repo.get_by_id(medicine_id)
        if not med:
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        docs = self.prediction_repo.get_pair_forecasts(facility_id, medicine_id)
        if not docs:
            raise NotFoundError(
                f"No persisted forecast found for facility '{facility_id}' and medicine '{medicine_id}'. Run POST /api/v1/predictions/run first."
            )
        parsed = [PredictionResultResponse(**d) for d in docs]
        by_horizon = {f"{p.forecast_horizon_days}d": p for p in parsed}
        primary = parsed[0]
        return MultiHorizonForecastResponse(
            facility_id=facility_id,
            facility_name=fac["name"],
            medicine_id=medicine_id,
            medicine_name=med["name"],
            model_name=primary.model_name,
            model_version=primary.model_version,
            evaluation_metrics=primary.evaluation_metrics,
            all_model_comparison=primary.all_model_comparison,
            forecasts_by_horizon=by_horizon,
        )

    def get_model_performance(
        self,
        principal: Optional[AuthenticatedPrincipal] = None,
    ) -> ModelPerformanceResponse:
        allowed_facilities = self._resolve_allowed_facilities(principal)
        # Read latest persisted 14-day (or any available) predictions without triggering training
        docs, _ = self.prediction_repo.list_predictions(
            horizon_days=self.ml_config.default_horizon,
            only_latest=True,
            allowed_facility_ids=allowed_facilities,
            page=1,
            page_size=1000,
        )
        if not docs:
            docs, _ = self.prediction_repo.list_predictions(
                only_latest=True,
                allowed_facility_ids=allowed_facilities,
                page=1,
                page_size=1000,
            )

        seen_pairs: set[tuple[str, str]] = set()
        models_summary: list[dict[str, Any]] = []
        selection_counts: Counter[str] = Counter()
        val_maes, val_rmses, val_wapes = [], [], []
        test_maes, test_rmses, test_wapes = [], [], []

        for d in docs:
            pair = (d["facility_id"], d["medicine_id"])
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)

            model_name = d.get("model_name", "moving_average")
            selection_counts[model_name] += 1
            comp = d.get("all_model_comparison", {})
            selected_comp = comp.get(model_name, {})
            val_m = selected_comp.get("validation", d.get("evaluation_metrics", {}))
            test_m = selected_comp.get("test", {})

            if val_m:
                val_maes.append(float(val_m.get("mae", 0.0)))
                val_rmses.append(float(val_m.get("rmse", 0.0)))
                val_wapes.append(float(val_m.get("wape", 0.0)))
            if test_m:
                test_maes.append(float(test_m.get("mae", 0.0)))
                test_rmses.append(float(test_m.get("rmse", 0.0)))
                test_wapes.append(float(test_m.get("wape", 0.0)))

            models_summary.append(
                {
                    "facility_id": d["facility_id"],
                    "facility_name": d.get("facility_name", ""),
                    "medicine_id": d["medicine_id"],
                    "medicine_name": d.get("medicine_name", ""),
                    "selected_model": model_name,
                    "model_version": d.get("model_version", self.ml_config.model_version),
                    "validation_metrics": val_m,
                    "test_metrics": test_m,
                    "all_model_comparison": comp,
                    "split_summary": d.get("split_summary", {}),
                }
            )

        return ModelPerformanceResponse(
            total_models=len(models_summary),
            model_selection_counts=dict(selection_counts),
            average_validation_metrics={
                "mae": round(sum(val_maes) / len(val_maes), 4) if val_maes else 0.0,
                "rmse": round(sum(val_rmses) / len(val_rmses), 4) if val_rmses else 0.0,
                "wape": round(sum(val_wapes) / len(val_wapes), 4) if val_wapes else 0.0,
            },
            average_test_metrics={
                "mae": round(sum(test_maes) / len(test_maes), 4) if test_maes else 0.0,
                "rmse": round(sum(test_rmses) / len(test_rmses), 4) if test_rmses else 0.0,
                "wape": round(sum(test_wapes) / len(test_wapes), 4) if test_wapes else 0.0,
            },
            models=models_summary,
        )
