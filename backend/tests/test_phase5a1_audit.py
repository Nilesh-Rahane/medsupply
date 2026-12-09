"""Phase 5A.1 Validation & Security Audit tests for Gemini SDK contract, grounding edge cases, auth, and concurrency."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import logging
from types import SimpleNamespace
from fastapi.testclient import TestClient
import pytest

from app.ai.config import AIConfig
from app.ai.context_builder import ContextBuilder
from app.ai.gemini_client import GeminiClient
from app.ai.response_validator import GroundingValidationContext, validate_gemini_response
from app.core.auth import AuthenticatedPrincipal, UserRole, create_signed_token
from app.core.config import get_settings
from app.core.exceptions import RateLimitError
from app.models.common import FacilityType, MedicineCategory, RiskLevel
from app.models.facility import FacilityCreate
from app.models.inventory import InventoryCreate
from app.models.medicine import MedicineCreate
from app.models.prediction import ConfidenceAssessment, PredictionResultCreate
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.prediction_repository import PredictionRepository
from app.services.assistant_service import SlidingWindowRateLimiter
from tests.conftest import FakeDatabase
from tests.test_phase5a_assistant import FAKE_GEMINI_KEY, TEST_AUTH_SECRET, _auth_headers, _seed_ai_test_data


def test_gemini_sdk_contract_store_false_max_tokens_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify exact google-genai Interactions API kwargs: model, store=False, max_output_tokens=800, timeout=12."""
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_GEMINI_KEY)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-hydrogen")
    monkeypatch.setenv("GEMINI_TIMEOUT_SECONDS", "12")
    monkeypatch.setenv("GEMINI_MAX_OUTPUT_TOKENS", "800")
    get_settings.cache_clear()

    recorded_kwargs: list[dict] = []

    class InspectingAsyncInteractions:
        async def create(self, **kwargs):
            recorded_kwargs.append(kwargs)
            return SimpleNamespace(
                output_text="Verified summary (SIMULATED).",
                usage={"total_input_tokens": 25, "total_output_tokens": 10, "total_tokens": 35},
            )

    monkeypatch.setattr(
        GeminiClient,
        "_create_sdk_client",
        lambda self: SimpleNamespace(aio=SimpleNamespace(interactions=InspectingAsyncInteractions())),
    )

    client = GeminiClient(AIConfig.from_settings())
    res = asyncio.run(client.generate_grounded_response(prompt="Test prompt", request_id="AI-sdkcheck"))
    assert res.ok is True
    assert len(recorded_kwargs) == 1
    kw = recorded_kwargs[0]
    assert kw["model"] == "gemini-4-hydrogen"
    assert kw["store"] is False
    assert kw["generation_config"]["max_output_tokens"] == 800
    assert kw["timeout"] == 12.0
    assert res.token_usage == {"input_tokens": 25, "output_tokens": 10, "total_tokens": 35}


def _sample_validation_setup() -> tuple[AIConfig, set[str], GroundingValidationContext, str]:
    cfg = AIConfig(
        api_key=FAKE_GEMINI_KEY,
        model="gemini-4-hydrogen",
        timeout_seconds=12,
        max_output_tokens=800,
        max_retries=2,
        max_question_chars=1000,
        max_history_turns=6,
        rate_limit_requests=30,
        rate_limit_window_seconds=60,
    )
    whitelist = {"6", "0", "25", "12"}
    vctx = GroundingValidationContext(
        allowed_dates={"2026-12-09", "2026-12-21"},
        allowed_units={"vials"},
        allowed_percentages=set(),
        authorized_facility_names={"Metro Care Hospital", "AI-FAC-1"},
        authorized_facility_codes={"AI-FAC-1"},
        unauthorized_facility_names={"North Clinic", "AI-FAC-2"},
        entity_metrics=[
            {
                "facility_names": ["Metro Care Hospital", "AI-FAC-1"],
                "medicine_names": ["Insulin Test", "AI-MED-1"],
                "available_quantity": 6,
                "reserved_quantity": 0,
                "safety_stock": 25,
                "stock_status": "critical",
            }
        ],
        data_gaps=[],
        conflicting_signals=[],
        has_executed_workflows=False,
    )
    fallback = "[SIMULATED DATA SUMMARY — Read-Only Advisory]\nMetro Care Hospital - Insulin Test: 6 avail (critical)."
    return cfg, whitelist, vctx, fallback


def test_grounding_audit_all_nine_adversarial_cases() -> None:
    """Audit all 9 grounding edge cases required in Phase 5A.1 Section 3."""
    cfg, whitelist, vctx, fallback = _sample_validation_setup()

    # Valid grounded sentence + verified ISO date passes cleanly
    ok_res = validate_gemini_response(
        "Metro Care Hospital has 6 available vials of Insulin Test before 2026-12-21 (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert ok_res.grounding_status == "grounded"

    # 1. Correct number with incorrect meaning (safety_stock 25 cited as available)
    r_meaning = validate_gemini_response(
        "Metro Care Hospital has 25 available vials of Insulin Test (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert r_meaning.grounding_status == "corrected_with_verified_data"

    # 2. Incorrect quantity previously hidden by permissive benign numbers (e.g. 100 or 15)
    r_qty = validate_gemini_response(
        "Metro Care Hospital has 100 vials available (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert r_qty.grounding_status == "corrected_with_verified_data"
    assert "100" in r_qty.unsupported_numbers

    # 3. Incorrect unit (6 boxes instead of vials)
    r_unit = validate_gemini_response(
        "Metro Care Hospital has 6 available boxes of Insulin Test (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert r_unit.grounding_status == "corrected_with_verified_data"

    # 4. Unsupported percentage / probability claim
    r_pct = validate_gemini_response(
        "Metro Care Hospital faces a 12% probability of stockout (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert r_pct.grounding_status == "corrected_with_verified_data"

    # 5. Unsupported ISO date (2029-12-31 not in allowed_dates)
    r_date = validate_gemini_response(
        "Metro Care Hospital batch expires on 2029-12-31 with 6 vials (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert r_date.grounding_status == "corrected_with_verified_data"

    # 6. Unsupported cross-facility comparison when only 1 authorized facility exists / mentions unauthorized facility
    r_cmp = validate_gemini_response(
        "Metro Care Hospital has lower stock compared to North Clinic (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert r_cmp.grounding_status == "corrected_with_verified_data"

    # 7. Passive workflow execution claim when no workflow was executed
    r_exec = validate_gemini_response(
        "The transfer has been executed for Metro Care Hospital (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert r_exec.grounding_status == "corrected_with_verified_data"

    # 8. Numbers written as words ('fifty vials', 'two hundred')
    r_words = validate_gemini_response(
        "Metro Care Hospital holds fifty vials in stock (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx,
    )
    assert r_words.grounding_status == "corrected_with_verified_data"
    assert any("50" in item for item in r_words.unsupported_numbers)

    # 9a. Missing data disclosure omitted
    vctx_gaps = GroundingValidationContext(
        allowed_dates=vctx.allowed_dates,
        allowed_units=vctx.allowed_units,
        authorized_facility_names=vctx.authorized_facility_names,
        data_gaps=["No persisted ML stockout predictions found for authorized facilities."],
    )
    r_gap = validate_gemini_response(
        "Metro Care Hospital holds 6 vials of Insulin Test with stable outlook (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx_gaps,
    )
    assert r_gap.grounding_status == "corrected_with_verified_data"

    # 9b. Conflicting signals omitted
    vctx_conflict = GroundingValidationContext(
        allowed_dates=vctx.allowed_dates,
        allowed_units=vctx.allowed_units,
        authorized_facility_names=vctx.authorized_facility_names,
        conflicting_signals=["Metro Care Hospital shows healthy current stock status but critical ML stockout risk over 7d"],
    )
    r_conf = validate_gemini_response(
        "Metro Care Hospital holds 6 vials of Insulin Test (SIMULATED).",
        whitelist,
        fallback,
        cfg,
        validation_context=vctx_conflict,
    )
    assert r_conf.grounding_status == "corrected_with_verified_data"


def test_context_builder_detects_cross_service_conflicting_signals(fake_db: FakeDatabase) -> None:
    """Verify ContextBuilder detects divergence between healthy inventory and critical ML prediction."""
    today = datetime.now(timezone.utc).date()
    fac = FacilityRepository(fake_db).upsert_facility(
        FacilityCreate(
            code="CONF-FAC-1",
            name="Conflict Clinic",
            type=FacilityType.CLINIC,
            region="Central",
            coordinates={"lat": 40.7, "lng": -74.0},
            storage_capacity_units=1000,
        ).model_dump()
    )
    med = MedicineRepository(fake_db).upsert_medicine(
        MedicineCreate(
            sku="CONF-MED-1",
            name="Amoxicillin Test",
            generic_name="Amoxicillin",
            category=MedicineCategory.ANTIBIOTIC,
            unit="tablets",
            is_critical=True,
            requires_cold_chain=False,
            unit_cost=5.0,
            default_lead_time_days=5,
            shelf_life_days=365,
        ).model_dump()
    )
    InventoryRepository(fake_db).upsert_inventory(
        InventoryCreate(
            facility_id=fac["id"],
            medicine_id=med["id"],
            quantity_on_hand=200,
            quantity_reserved=0,
            safety_stock=40,
            reorder_point=80,
            max_capacity=500,
            lead_time_days=5,
        ).model_dump()
    )
    PredictionRepository(fake_db).upsert_run_prediction(
        PredictionResultCreate(
            facility_id=fac["id"],
            facility_code=fac["code"],
            facility_name=fac["name"],
            medicine_id=med["id"],
            medicine_sku=med["sku"],
            medicine_name=med["name"],
            unit=med["unit"],
            run_id="RUN-CONF",
            run_date=today,
            forecast_horizon_days=7,
            predicted_daily_demand=45.0,
            total_predicted_demand=315.0,
            avg_daily_consumption=45.0,
            available_stock=200,
            safety_stock=40,
            lead_time_days=5,
            eligible_incoming_stock=0,
            expected_stock_after_lead_time=0.0,
            days_of_inventory_remaining=4.4,
            risk_level=RiskLevel.HIGH,
            risk_score=75.0,
            stockout_risk=True,
            safety_stock_breach=True,
            procurement_lead_time_risk=True,
            model_name="moving_average",
            model_version="1.0",
            confidence="MEDIUM",
            confidence_details=ConfidenceAssessment(
                confidence_category="MEDIUM",
                confidence_score=0.68,
                is_calibrated_probability=False,
                uncertainty_explanation="Uncalibrated.",
            ),
            explanation="High demand surge.",
        ).model_dump()
    )
    principal = AuthenticatedPrincipal(actor_id="admin-1", role=UserRole.ADMIN)
    ctx = ContextBuilder(fake_db).build(principal, ("inventory", "stockout_prediction"), "Check inventory and risk")
    assert len(ctx.validation_context.conflicting_signals) >= 1
    assert "high" in ctx.validation_context.conflicting_signals[0].lower()


def test_bearer_token_never_logged_and_concurrent_rate_limiter(
    api_client: TestClient,
    fake_db: FakeDatabase,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Bearer tokens are never logged across responses and concurrent rate limiting enforces exact quota."""
    monkeypatch.setenv("AUTH_SECRET_KEY", TEST_AUTH_SECRET)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    ids = _seed_ai_test_data(fake_db)
    token = create_signed_token("audit-viewer", UserRole.VIEWER, [ids["fac_1"]], secret_key=TEST_AUTH_SECRET)
    headers = {"Authorization": f"Bearer {token}"}

    with caplog.at_level(logging.DEBUG):
        ok_resp = api_client.post("/api/v1/assistant/chat", json={"question": "Stock status?"}, headers=headers)
        forbid_resp = api_client.post(
            "/api/v1/assistant/chat",
            json={"question": "Stock status?", "facility_id": ids["fac_2"]},
            headers=headers,
        )

    assert ok_resp.status_code == 200
    assert forbid_resp.status_code == 403
    assert token not in caplog.text
    assert TEST_AUTH_SECRET not in caplog.text

    # Concurrent rate limiter verification (thread-safe sliding window)
    limiter = SlidingWindowRateLimiter()
    results: list[str] = []

    def _hit(_idx: int) -> str:
        try:
            limiter.check_and_record("concurrent-actor", max_requests=5, window_seconds=60)
            return "allowed"
        except RateLimitError:
            return "limited"

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(_hit, range(12)))

    assert results.count("allowed") == 5
    assert results.count("limited") == 7
    # Different actor has independent bucket
    limiter.check_and_record("other-actor", max_requests=5, window_seconds=60)
