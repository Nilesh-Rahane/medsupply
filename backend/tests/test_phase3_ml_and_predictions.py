"""Comprehensive Phase 3 tests for ML pipeline, forecasting, stockout prediction, and APIs."""

from datetime import date, timedelta
from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from app.core.exceptions import ValidationDomainError
from app.ml.config import MLConfig
from app.ml.confidence import assess_prediction_confidence
from app.ml.dataset_builder import chronological_split
from app.ml.evaluation import compute_mae, compute_rmse, compute_wape, evaluate_predictions
from app.ml.explanations import build_stockout_explanation
from app.ml.feature_engineering import FEATURE_COLUMNS, build_time_series_features
from app.ml.forecasting import (
    DemandForecastingEngine,
    ExponentialSmoothingForecaster,
    MovingAverageForecaster,
    RandomForestDemandForecaster,
)
from app.ml.model_registry import ModelRegistry
from app.ml.preprocessing import preprocess_consumption_series
from app.ml.stockout_predictor import StockoutPredictor
from app.models.common import RiskLevel
from app.models.prediction import PredictionRunRequest
from app.services.seed_service import SeedService
from app.services.stockout_service import StockoutService
from tests.conftest import FakeDatabase


def _make_synthetic_records(days: int = 100, start: date = date(2026, 8, 1)) -> list[dict]:
    rng = np.random.default_rng(42)
    records = []
    for i in range(days):
        d = start + timedelta(days=i)
        base = 5.0 + (0.8 if d.weekday() < 5 else -1.2) + 0.02 * i
        units = round(max(0.0, float(base + rng.normal(0.0, 0.4))), 2)
        records.append({"date": d.isoformat(), "units_consumed": units})
    return records


def test_preprocessing_missing_dates_duplicates_and_negative_validation() -> None:
    records = [
        {"date": "2026-10-03", "units_consumed": 4.0},
        {"date": "2026-10-01", "units_consumed": 2.0},
        {"date": "2026-10-01", "units_consumed": 3.0},  # duplicate -> summed to 5.0
    ]
    df, quality = preprocess_consumption_series(records)

    assert len(df) == 3  # 2026-10-01, 2026-10-02 (filled 0.0), 2026-10-03
    assert df["date"].tolist() == [date(2026, 10, 1), date(2026, 10, 2), date(2026, 10, 3)]
    assert df["units_consumed"].tolist() == [5.0, 0.0, 4.0]
    assert df["is_synthetic_zero_fill"].tolist() == [False, True, False]
    assert quality["duplicate_records_merged"] == 1
    assert quality["missing_dates_filled"] == 1
    assert quality["observed_days"] == 2

    with pytest.raises(ValidationDomainError):
        preprocess_consumption_series([{"date": "2026-10-01", "units_consumed": -1.5}])


def test_feature_engineering_and_rolling_window_leakage_prevention() -> None:
    records = _make_synthetic_records(60)
    df1, _ = preprocess_consumption_series(records)
    df2 = df1.copy()
    # Mutate future target values at index >= 30
    df2.loc[30:, "units_consumed"] = 999.0

    ctx = {
        "available_stock": 50.0,
        "reserved_quantity": 5.0,
        "avg_daily_consumption": 5.0,
        "safety_stock": 20.0,
        "lead_time_days": 4.0,
    }
    feat1 = build_time_series_features(df1, inventory_context=ctx)
    feat2 = build_time_series_features(df2, inventory_context=ctx)

    for col in FEATURE_COLUMNS:
        assert col in feat1.columns

    # Features for predicting row 30 (which is index 29 after dropping t=0) MUST be strictly identical
    # because only observations up to row 29 (t-1) are allowed!
    row_idx = 29
    assert feat1.loc[row_idx, "date"] == df1.loc[30, "date"]
    assert feat1.loc[row_idx, FEATURE_COLUMNS].equals(feat2.loc[row_idx, FEATURE_COLUMNS])


def test_chronological_splitting_preserves_order_and_separation() -> None:
    df, _ = preprocess_consumption_series(_make_synthetic_records(100))
    splits = chronological_split(df, train_ratio=0.70, val_ratio=0.15)

    assert len(splits.train) == 70
    assert len(splits.val) == 15
    assert len(splits.test) == 15
    assert splits.train["date"].max() < splits.val["date"].min()
    assert splits.val["date"].max() < splits.test["date"].min()
    assert splits.summary["split_mode"] == "chronological_ordered"


def test_evaluation_metrics_and_wape_zero_demand_safety() -> None:
    y_true = [10.0, 20.0, 30.0]
    y_pred = [12.0, 18.0, 30.0]
    assert compute_mae(y_true, y_pred) == pytest.approx(4.0 / 3.0, abs=1e-3)
    assert compute_rmse(y_true, y_pred) == pytest.approx(np.sqrt(8.0 / 3.0), abs=1e-3)
    assert compute_wape(y_true, y_pred) == pytest.approx(4.0 / 60.0, abs=1e-3)

    # Zero actual demand must never divide by zero
    assert compute_wape([0.0, 0.0], [0.0, 0.0]) == 0.0
    assert compute_wape([0.0, 0.0], [1.0, 0.0]) == 1.0
    metrics = evaluate_predictions([0.0, 0.0], [0.0, 0.0])
    assert metrics == {"mae": 0.0, "rmse": 0.0, "wape": 0.0}


def test_models_comparison_selection_and_multi_horizon_forecasts() -> None:
    df, _ = preprocess_consumption_series(_make_synthetic_records(120))
    config = MLConfig()
    engine = DemandForecastingEngine(config)

    # Individual model checks
    ma = MovingAverageForecaster(window=7)
    ma_preds = ma.predict_series_stepwise(df["units_consumed"].tolist(), steps=7)
    assert len(ma_preds) == 7 and all(p >= 0.0 for p in ma_preds)

    es = ExponentialSmoothingForecaster(alpha=0.3).fit(df.iloc[:80])
    es_preds = es.predict_on_dates(df["units_consumed"].tolist(), [date(2026, 12, 1) + timedelta(days=i) for i in range(7)])
    assert len(es_preds) == 7 and all(p >= 0.0 for p in es_preds)

    feat_df = build_time_series_features(df, {"available_stock": 40, "lead_time_days": 5})
    rf = RandomForestDemandForecaster(config).fit(feat_df.iloc[:80])
    rf_preds = rf.predict_recursive(df["units_consumed"].tolist(), date(2026, 12, 1), 7, {"available_stock": 40})
    assert len(rf_preds) == 7 and all(p >= 0.0 for p in rf_preds)

    # Full train & validation selection
    bundle = engine.train_and_select(df, inventory_context={"available_stock": 40, "lead_time_days": 5})
    assert bundle.selected_model_name in {"moving_average", "exponential_smoothing", "random_forest"}
    assert set(bundle.all_model_comparison.keys()) == {"moving_average", "exponential_smoothing", "random_forest"}

    # Verify best model actually matches minimum validation RMSE
    best_by_rmse = min(
        bundle.all_model_comparison.keys(),
        key=lambda k: (bundle.all_model_comparison[k]["validation"]["rmse"], bundle.all_model_comparison[k]["validation"]["mae"]),
    )
    assert bundle.selected_model_name == best_by_rmse

    # Multi-horizon 7, 14, 30 days
    for h in (7, 14, 30):
        series = engine.generate_forecast(bundle, df, horizon_days=h)
        assert len(series) == h
        assert all(p["predicted_units"] >= 0.0 and p["lower_bound"] <= p["predicted_units"] <= p["upper_bound"] for p in series)


def test_stockout_predictor_confidence_and_explanation() -> None:
    predictor = StockoutPredictor(critical_days=3.0, high_days=7.0, watch_days=14.0)

    # Critical risk + safety stock breach + lead time risk
    crit = predictor.evaluate(
        available_stock=5,
        predicted_daily_demand=4.5,
        historical_avg_consumption=4.3,
        safety_stock=35,
        lead_time_days=5,
        eligible_incoming_stock=0,
        is_critical_medicine=True,
    )
    assert crit["risk_level"] == RiskLevel.CRITICAL
    assert crit["estimated_stockout_days"] == pytest.approx(1.11, abs=0.01)
    assert crit["safety_stock_breach"] is True
    assert crit["procurement_lead_time_risk"] is True
    assert crit["expected_stock_after_lead_time"] < 0

    # Eligible incoming stock mitigates expected post-lead-time stock
    mitigated = predictor.evaluate(
        available_stock=5,
        predicted_daily_demand=4.5,
        historical_avg_consumption=4.3,
        safety_stock=35,
        lead_time_days=5,
        eligible_incoming_stock=80,
    )
    assert mitigated["expected_stock_after_lead_time"] == pytest.approx(62.5, abs=0.1)
    assert mitigated["procurement_lead_time_risk"] is False

    # Zero demand handling (never Inf or NaN)
    zero = predictor.evaluate(
        available_stock=50,
        predicted_daily_demand=0.0,
        historical_avg_consumption=0.0,
        safety_stock=20,
        lead_time_days=4,
    )
    assert zero["estimated_stockout_days"] is None
    assert zero["risk_level"] == RiskLevel.HEALTHY

    # Confidence assessment
    df, quality = preprocess_consumption_series(_make_synthetic_records(120))
    conf = assess_prediction_confidence(df, quality, {"rmse": 0.45, "wape": 0.08}, horizon_days=14)
    assert conf["is_calibrated_probability"] is False
    assert conf["confidence_category"] in {"HIGH", "MEDIUM", "LOW"}
    assert 0.0 < conf["confidence_score"] < 1.0

    # Explanation
    narrative, drivers, action = build_stockout_explanation(
        facility_name="Metro General Hospital",
        medicine_name="Insulin Glargine",
        unit="vials",
        available_stock=5,
        historical_avg_consumption=4.3,
        predicted_daily_demand=4.5,
        estimated_stockout_days=1.11,
        safety_stock=35,
        lead_time_days=5,
        eligible_incoming_stock=0,
        risk_level=RiskLevel.CRITICAL,
        safety_stock_breach=True,
        procurement_lead_time_risk=True,
    )
    assert "Metro General Hospital" in narrative
    assert "CRITICAL" in narrative
    assert len(drivers) >= 3
    assert len(action) > 0


def test_empty_history_fallback_and_reproducibility(fake_db: FakeDatabase) -> None:
    df_empty, quality = preprocess_consumption_series([])
    engine = DemandForecastingEngine()
    bundle = engine.train_and_select(df_empty)
    assert bundle.fallback_used is True
    assert bundle.selected_model_name == "moving_average"
    assert quality["observed_days"] == 0

    # Reproducibility test
    df, _ = preprocess_consumption_series(_make_synthetic_records(90))
    b1 = engine.train_and_select(df, {"available_stock": 25})
    b2 = engine.train_and_select(df, {"available_stock": 25})
    assert b1.selected_model_name == b2.selected_model_name
    assert b1.validation_metrics == b2.validation_metrics
    f1 = engine.generate_forecast(b1, df, 7, start_date=date(2026, 12, 1))
    f2 = engine.generate_forecast(b2, df, 7, start_date=date(2026, 12, 1))
    assert f1 == f2


def test_prediction_persistence_endpoints_scenarios_and_errors(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Isolate registry in-memory for tests
    test_registry = ModelRegistry(persist_to_disk=False)
    monkeypatch.setattr("app.services.stockout_service._DEFAULT_REGISTRY", test_registry)

    SeedService(fake_db).seed_all()
    fac_a = fake_db.facilities.find_one({"code": "FAC-001"})
    fac_b = fake_db.facilities.find_one({"code": "FAC-002"})
    fac_c = fake_db.facilities.find_one({"code": "FAC-003"})
    med_x = fake_db.medicines.find_one({"sku": "MED-001"})
    med_z = fake_db.medicines.find_one({"sku": "MED-003"})
    assert fac_a and fac_b and fac_c and med_x and med_z

    monkeypatch.setenv("AUTH_SECRET_KEY", "phase3-test-secret")
    get_settings.cache_clear()
    admin_token = create_signed_token("test-admin", UserRole.ADMIN, [], secret_key="phase3-test-secret")
    auth_headers = {"Authorization": f"Bearer {admin_token}"}

    # Run predictions for Scenario A, B, C facilities via API
    for idx, fac_doc in enumerate((fac_a, fac_b, fac_c)):
        resp = api_client.post(
            "/api/v1/predictions/run",
            json={"facility_id": str(fac_doc["_id"]), "horizons": [7, 14, 30]},
            headers={**auth_headers, "Idempotency-Key": f"phase3-run-{idx}-key"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["pairs_evaluated"] == 5
        assert body["predictions_persisted"] == 15
        assert body["data_label"] == "SIMULATED"

    # Re-running with same Idempotency-Key & payload must not duplicate records
    count_before = fake_db.prediction_results.count_documents()
    rerun = api_client.post(
        "/api/v1/predictions/run",
        json={"facility_id": str(fac_a["_id"]), "horizons": [7, 14, 30]},
        headers={**auth_headers, "Idempotency-Key": "phase3-run-0-key"},
    )
    assert rerun.status_code == 200
    assert fake_db.prediction_results.count_documents() == count_before

    # Scenario A: FAC-001 + MED-001 (5 units) -> CRITICAL risk calculated from 120d history
    scen_a = api_client.get(f"/api/v1/predictions/forecast/{fac_a['_id']}/{med_x['_id']}", headers=auth_headers)
    assert scen_a.status_code == 200
    scen_a_14 = scen_a.json()["forecasts_by_horizon"]["14d"]
    assert scen_a_14["available_stock"] == 5
    assert scen_a_14["risk_level"] == "critical"
    assert scen_a_14["safety_stock_breach"] is True
    assert scen_a_14["days_of_inventory_remaining"] < 3.0

    # Scenario B: FAC-002 + MED-001 (100 units) -> HEALTHY above safety stock
    scen_b = api_client.get(f"/api/v1/predictions/forecast/{fac_b['_id']}/{med_x['_id']}", headers=auth_headers)
    assert scen_b.status_code == 200
    scen_b_14 = scen_b.json()["forecasts_by_horizon"]["14d"]
    assert scen_b_14["available_stock"] == 100
    assert scen_b_14["risk_level"] == "healthy"
    assert scen_b_14["safety_stock_breach"] is False

    # Scenario C: FAC-003 + MED-003 (240 units) -> remains HEALTHY after 30d horizon
    scen_c = api_client.get(f"/api/v1/predictions/forecast/{fac_c['_id']}/{med_z['_id']}", headers=auth_headers)
    assert scen_c.status_code == 200
    scen_c_30 = scen_c.json()["forecasts_by_horizon"]["30d"]
    assert scen_c_30["available_stock"] == 240
    assert scen_c_30["available_stock"] - scen_c_30["total_predicted_demand"] > scen_c_30["safety_stock"]

    # Overview, list, detail, facility, medicine, model-performance endpoints
    ov = api_client.get("/api/v1/predictions/overview?horizon_days=14", headers=auth_headers)
    assert ov.status_code == 200
    assert ov.json()["total_predictions"] == 15
    assert ov.json()["critical_count"] >= 1

    lst = api_client.get("/api/v1/predictions?horizon_days=14&page=1&page_size=5", headers=auth_headers)
    assert lst.status_code == 200
    assert lst.json()["total"] == 15
    pred_id = lst.json()["items"][0]["id"]

    detail = api_client.get(f"/api/v1/predictions/{pred_id}", headers=auth_headers)
    assert detail.status_code == 200
    assert detail.json()["id"] == pred_id

    fac_preds = api_client.get(f"/api/v1/predictions/facility/{fac_a['_id']}?horizon_days=14", headers=auth_headers)
    assert fac_preds.status_code == 200
    assert fac_preds.json()["total"] == 5

    med_preds = api_client.get(f"/api/v1/predictions/medicine/{med_x['_id']}?horizon_days=14", headers=auth_headers)
    assert med_preds.status_code == 200
    assert med_preds.json()["total"] == 3

    perf = api_client.get("/api/v1/predictions/model-performance", headers=auth_headers)
    assert perf.status_code == 200
    assert perf.json()["total_models"] == 15
    assert "mae" in perf.json()["average_validation_metrics"]

    # Invalid IDs -> 404
    assert api_client.get("/api/v1/predictions/nonexistent-id", headers=auth_headers).status_code == 404
    assert api_client.get("/api/v1/predictions/facility/bad-fac", headers=auth_headers).status_code == 404
    assert api_client.get("/api/v1/predictions/medicine/bad-med", headers=auth_headers).status_code == 404
    assert api_client.get(f"/api/v1/predictions/forecast/bad-fac/{med_x['_id']}", headers=auth_headers).status_code == 404
    assert api_client.get(f"/api/v1/predictions/forecast/{fac_a['_id']}/bad-med", headers=auth_headers).status_code == 404
