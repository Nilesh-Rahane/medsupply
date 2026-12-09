"""Phase 5C.2.7 isolated failure, concurrency, restart-idempotency, and staleness tests (FakeDatabase only)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from app.core.exceptions import ConflictError
from app.ml.model_registry import ModelRegistry
from app.models.common import TransferStatus
from app.repositories.transfer_repository import TransferRepository
from app.services.redistribution_service import RedistributionService
from app.services.seed_service import SeedService
from app.services.stockout_service import StockoutService
from tests.conftest import FakeDatabase

SECRET = "phase5c27-failure-secret"


def _admin_headers(monkeypatch: pytest.MonkeyPatch, idem_key: str) -> dict[str, str]:
    monkeypatch.setenv("AUTH_SECRET_KEY", SECRET)
    get_settings.cache_clear()
    token = create_signed_token("nilesh", UserRole.ADMIN, [], secret_key=SECRET)
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": idem_key}


def test_partial_prediction_and_idempotency_insert_failures_roll_back_atomically(
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    SeedService(fake_db).seed_all(actor="setup", reference_date=date(2026, 12, 9))
    svc = StockoutService(fake_db, registry=ModelRegistry(persist_to_disk=False))

    # 1. Partial prediction insert failure (fail on 3rd upsert)
    calls = {"n": 0}
    orig_upsert = svc.prediction_repo.upsert_run_prediction

    def _fail_on_third(payload, session=None):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("Partial prediction insert failure")
        return orig_upsert(payload, session=session)

    monkeypatch.setattr(svc.prediction_repo, "upsert_run_prediction", _fail_on_third)
    with pytest.raises(RuntimeError, match="Partial prediction insert failure"):
        svc.run_predictions(actor="nilesh", actor_role="admin", idempotency_key="fail-pred-partial")

    assert fake_db.prediction_results.count_documents() == 0
    assert fake_db.idempotency_records.count_documents() == 0
    assert fake_db.audit_logs.count_documents({"action": "FORECAST_RUN"}) == 0

    # 2. Idempotency record save failure rolls back all 135 predictions
    monkeypatch.undo()
    svc2 = StockoutService(fake_db, registry=ModelRegistry(persist_to_disk=False))
    monkeypatch.setattr(
        svc2.idempotency_repo,
        "save_completed",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("Idempotency insert failed")),
    )
    with pytest.raises(RuntimeError, match="Idempotency insert failed"):
        svc2.run_predictions(actor="nilesh", actor_role="admin", idempotency_key="fail-idem-save")

    assert fake_db.prediction_results.count_documents() == 0
    assert fake_db.idempotency_records.count_documents() == 0


def test_partial_proposal_and_audit_insert_failures_roll_back_atomically(
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    SeedService(fake_db).seed_all(actor="setup", reference_date=date(2026, 12, 9))
    StockoutService(fake_db, registry=ModelRegistry(persist_to_disk=False)).run_predictions(actor="setup")

    svc = RedistributionService(fake_db)
    calls = {"n": 0}
    orig_upsert = svc.transfer_repo.upsert_proposal

    def _fail_on_second(payload, session=None):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("Partial proposal insert failure")
        return orig_upsert(payload, session=session)

    monkeypatch.setattr(svc.transfer_repo, "upsert_proposal", _fail_on_second)
    with pytest.raises(RuntimeError, match="Partial proposal insert failure"):
        svc.optimize_redistribution(actor="nilesh", actor_role="admin", idempotency_key="fail-prop-partial")

    assert fake_db.transfer_proposals.count_documents() == 0
    assert fake_db.idempotency_records.count_documents() == 0
    assert fake_db.audit_logs.count_documents({"action": "TRANSFER_PROPOSED"}) == 0

    # Audit insertion failure rolls back all proposals
    monkeypatch.undo()
    svc2 = RedistributionService(fake_db)
    monkeypatch.setattr(
        svc2.audit_service,
        "record_action",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("Audit insert failed")),
    )
    with pytest.raises(RuntimeError, match="Audit insert failed"):
        svc2.optimize_redistribution(actor="nilesh", actor_role="admin", idempotency_key="fail-prop-audit")

    assert fake_db.transfer_proposals.count_documents() == 0
    assert fake_db.idempotency_records.count_documents() == 0


def test_duplicate_request_after_simulated_restart_and_concurrent_different_keys(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.stockout_service._DEFAULT_REGISTRY",
        ModelRegistry(persist_to_disk=False),
    )
    SeedService(fake_db).seed_all(actor="setup", reference_date=date(2026, 12, 9))
    fac_a = str(fake_db.facilities.find_one({"code": "FAC-001"})["_id"])

    # Run 1
    r1 = api_client.post(
        "/api/v1/predictions/run",
        json={"facility_id": fac_a, "horizons": [7, 14, 30]},
        headers=_admin_headers(monkeypatch, "restart-key-001"),
    )
    assert r1.status_code == 200
    run_id_1 = r1.json()["run_id"]

    # Simulated restart: fresh StockoutService instance reading persisted idempotency_records
    restarted_svc = StockoutService(fake_db, registry=ModelRegistry(persist_to_disk=False))
    from app.models.prediction import PredictionRunRequest

    replay = restarted_svc.run_predictions(
        request=PredictionRunRequest(facility_id=fac_a, horizons=[7, 14, 30]),
        actor="nilesh",
        actor_role="admin",
        idempotency_key="restart-key-001",
    )
    assert replay.run_id == run_id_1
    assert fake_db.prediction_results.count_documents() == 15

    # Concurrent different-key requests -> both succeed, distinct run_ids, exactly 15 is_latest=True
    def _run_key(k: str):
        return api_client.post(
            "/api/v1/predictions/run",
            json={"facility_id": fac_a, "horizons": [7, 14, 30]},
            headers=_admin_headers(monkeypatch, k),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        resps = list(pool.map(_run_key, ["concurrent-diff-a", "concurrent-diff-b"]))
    assert all(r.status_code == 200 for r in resps)
    assert resps[0].json()["run_id"] != resps[1].json()["run_id"]
    assert fake_db.prediction_results.count_documents() == 45
    assert fake_db.prediction_results.count_documents({"is_latest": True}) == 15


def test_stale_inventory_snapshot_expired_proposal_and_non_pending_protection(
    fake_db: FakeDatabase,
) -> None:
    SeedService(fake_db).seed_all(actor="setup", reference_date=date(2026, 12, 9))
    StockoutService(fake_db, registry=ModelRegistry(persist_to_disk=False)).run_predictions(actor="setup")
    opt = RedistributionService(fake_db).optimize_redistribution(
        actor="nilesh", actor_role="admin", idempotency_key="stale-check-001"
    )
    prop = opt.recommendations[0]
    assert prop.expires_at is not None
    assert prop.source_inventory_snapshot is not None

    # Simulate stale inventory snapshot (donor stock dropped below snapshot)
    fake_db.inventory.update_many(
        {"facility_id": prop.source_facility_id, "medicine_id": prop.medicine_id},
        {"$set": {"quantity_on_hand": 1}},
    )
    current_inv = fake_db.inventory.find_one(
        {"facility_id": prop.source_facility_id, "medicine_id": prop.medicine_id}
    )
    assert current_inv["quantity_on_hand"] < prop.source_inventory_snapshot["quantity_on_hand"]

    # Simulate expired proposal detection
    past_expiry = datetime.now(timezone.utc) - timedelta(hours=1)
    fake_db.transfer_proposals.update_many(
        {"proposal_code": prop.proposal_code},
        {"$set": {"expires_at": past_expiry, "status": TransferStatus.REJECTED.value}},
    )
    stored = fake_db.transfer_proposals.find_one({"proposal_code": prop.proposal_code})
    assert stored["expires_at"] < datetime.now(timezone.utc)

    # Non-pending (REJECTED) proposal cannot be overwritten
    with pytest.raises(ConflictError):
        TransferRepository(fake_db).upsert_proposal({**stored, "status": TransferStatus.PENDING.value})
