"""Phase 5C.2.5 isolated dry-run & persistence-readiness tests (FakeDatabase only)."""

from datetime import date
import pytest

from app.core.exceptions import TransactionUnsupportedError
from app.core.transactions import run_in_transaction
from app.ml.model_registry import ModelRegistry
from app.models.common import TransferStatus
from app.services.redistribution_service import RedistributionService
from app.services.seed_service import SeedService
from app.services.stockout_service import StockoutService
from tests.conftest import FakeDatabase


def test_prediction_persistence_idempotency_and_historical_preservation(fake_db: FakeDatabase) -> None:
    SeedService(fake_db).seed_all(actor="test-admin", reference_date=date(2026, 12, 8))

    inv_before = list(fake_db.inventory.find({}))
    cons_count_before = fake_db.consumption_history.count_documents()
    batches_before = list(fake_db.expiry_batches.find({}))

    # Day 1 prediction run
    svc_day1 = StockoutService(
        fake_db,
        registry=ModelRegistry(persist_to_disk=False),
        reference_date=date(2026, 12, 8),
    )
    run1 = svc_day1.run_predictions(actor="test-admin")
    assert run1.predictions_persisted == 135
    assert fake_db.prediction_results.count_documents({"is_latest": True}) == 135

    # Repeat run on Day 1 -> no duplicate is_latest=True records
    run1_dup = svc_day1.run_predictions(actor="test-admin")
    assert run1_dup.predictions_persisted == 135
    assert fake_db.prediction_results.count_documents() == 135
    assert fake_db.prediction_results.count_documents({"is_latest": True}) == 135

    # Day 2 run -> preserves Day 1 historical snapshots (is_latest=False) and sets Day 2 as is_latest=True
    svc_day2 = StockoutService(
        fake_db,
        registry=ModelRegistry(persist_to_disk=False),
        reference_date=date(2026, 12, 9),
    )
    run2 = svc_day2.run_predictions(actor="test-admin")
    assert run2.predictions_persisted == 135
    assert fake_db.prediction_results.count_documents() == 270
    assert fake_db.prediction_results.count_documents({"is_latest": True}) == 135
    assert fake_db.prediction_results.count_documents({"is_latest": False}) == 135

    # Verify schema fields & uncalibrated confidence
    sample = fake_db.prediction_results.find_one({"is_latest": True})
    assert sample is not None
    assert sample["is_simulated"] is True
    assert sample["data_label"] == "SIMULATED"
    assert sample["confidence_details"]["is_calibrated_probability"] is False

    # Verify zero source collection mutation
    assert list(fake_db.inventory.find({})) == inv_before
    assert fake_db.consumption_history.count_documents() == cons_count_before
    assert list(fake_db.expiry_batches.find({})) == batches_before


def test_redistribution_proposal_pending_only_idempotency_and_no_inventory_mutation(
    fake_db: FakeDatabase,
) -> None:
    SeedService(fake_db).seed_all(actor="test-admin", reference_date=date(2026, 12, 9))
    StockoutService(
        fake_db,
        registry=ModelRegistry(persist_to_disk=False),
        reference_date=date(2026, 12, 9),
    ).run_predictions(actor="test-admin")

    inv_before = list(fake_db.inventory.find({}))
    batches_before = list(fake_db.expiry_batches.find({}))

    svc = RedistributionService(fake_db, reference_date=date(2026, 12, 9))
    res1 = svc.optimize_redistribution(actor="test-admin")
    assert res1.recommendations_created > 0
    count_after_first = fake_db.transfer_proposals.count_documents()

    # Repeat run on same date -> proposal_code upsert prevents duplicate documents
    res2 = svc.optimize_redistribution(actor="test-admin")
    assert res2.recommendations_created == res1.recommendations_created
    assert fake_db.transfer_proposals.count_documents() == count_after_first

    # Verify pending-only, unapproved, unexecuted, SIMULATED
    for prop in fake_db.transfer_proposals.find({}):
        assert prop["status"] == TransferStatus.PENDING.value
        assert prop["human_approved"] is False
        assert prop["transfer_executed"] is False
        assert prop["is_simulated"] is True
        assert prop["data_label"] == "SIMULATED"

    # Zero inventory / batch mutation
    assert list(fake_db.inventory.find({})) == inv_before
    assert list(fake_db.expiry_batches.find({})) == batches_before


def test_transaction_unavailable_fail_closed_behavior() -> None:
    class StandaloneLikeDb:
        client = None

    with pytest.raises(TransactionUnsupportedError):
        run_in_transaction(StandaloneLikeDb(), lambda _session: None)  # type: ignore[arg-type]
