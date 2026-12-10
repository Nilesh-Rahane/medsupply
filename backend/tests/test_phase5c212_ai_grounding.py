"""Phase 5C.2.12 backend tests: AI grounding improvements, window key extraction, and 11-proposal context."""

from datetime import date
import pytest

from app.ai.config import AIConfig
from app.ai.context_builder import ContextBuilder, extract_numbers
from app.ai.intent_classifier import classify_question
from app.ai.response_validator import validate_gemini_response
from app.core.auth import AuthenticatedPrincipal, UserRole
from app.ml.model_registry import ModelRegistry
from app.services.redistribution_service import RedistributionService
from app.services.seed_service import SeedService
from app.services.stockout_service import StockoutService
from tests.conftest import FakeDatabase


def test_extract_numbers_captures_expiry_and_horizon_keys_without_loosening_validator() -> None:
    payload = {
        "expiry_intelligence": {
            "overview": {
                "expiring_within_7_days": {"batch_count": 0, "available_units": 0},
                "expiring_within_30_days": {"batch_count": 7, "available_units": 339},
            }
        }
    }
    nums = extract_numbers(payload)
    assert "7" in nums
    assert "30" in nums
    assert "339" in nums

    cfg = AIConfig(
        api_key="test-key",
        model="gemini-3.5-flash-lite",
        timeout_seconds=12,
        max_output_tokens=800,
        max_retries=1,
        max_question_chars=1000,
        max_history_turns=6,
        rate_limit_requests=20,
        rate_limit_window_seconds=60,
    )
    ok = validate_gemini_response(
        raw_text="In the simulated data, 7 batches (339 units) expire within 30 days.",
        numeric_whitelist=nums,
        deterministic_fallback="FALLBACK",
        config=cfg,
    )
    assert ok.grounding_status == "grounded"

    # Arbitrary ungrounded number (42) must still be rejected
    bad = validate_gemini_response(
        raw_text="There are 42 batches expiring within 30 days.",
        numeric_whitelist=nums,
        deterministic_fallback="FALLBACK",
        config=cfg,
    )
    assert bad.grounding_status == "corrected_with_verified_data"
    assert "42" in bad.unsupported_numbers


@pytest.mark.anyio
async def test_context_builder_includes_all_11_redistribution_proposals(fake_db: FakeDatabase) -> None:
    ref_date = date(2026, 12, 9)
    SeedService(fake_db).seed_all(actor="setup", reference_date=ref_date)
    StockoutService(
        fake_db,
        registry=ModelRegistry(persist_to_disk=False),
        reference_date=ref_date,
    ).run_predictions(actor="setup")
    opt_resp = RedistributionService(fake_db, reference_date=ref_date).optimize_redistribution(
        actor="nilesh", actor_role="admin", idempotency_key="ctx-11-props"
    )
    expected_total = sum(rec.quantity for rec in opt_resp.recommendations)

    cb = ContextBuilder(fake_db)
    admin_p = AuthenticatedPrincipal(actor_id="nilesh", role=UserRole.ADMIN, allowed_facility_ids=[])
    ir = classify_question("Explain the existing 11 pending redistribution proposals.")
    ctx = await cb.build_hybrid(
        principal=admin_p,
        categories=ir.categories,
        question="Explain the existing 11 pending redistribution proposals.",
        use_structured=ir.use_structured,
        use_rag=ir.use_rag,
    )
    red = ctx.context_payload["redistribution_intelligence"]
    assert red["recommendations_count"] == 11
    assert len(red["recommendations"]) == 11
    assert red["total_recommended_units"] == expected_total
    assert str(expected_total) in ctx.numeric_whitelist
    assert "11" in ctx.numeric_whitelist
