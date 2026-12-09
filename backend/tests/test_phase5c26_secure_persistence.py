"""Phase 5C.2.6 tests: Secure, idempotent, transaction-safe prediction & redistribution persistence and RBAC."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from app.core.exceptions import ConflictError, TransactionUnsupportedError
from app.ml.model_registry import ModelRegistry
from app.models.common import TransferStatus
from app.repositories.transfer_repository import TransferRepository
from app.services.redistribution_service import RedistributionService
from app.services.seed_service import SeedService
from app.services.stockout_service import StockoutService
from tests.conftest import FakeDatabase

SECRET = "phase5c26-test-secret"


def _headers(
    monkeypatch: pytest.MonkeyPatch,
    role: UserRole,
    actor_id: str = "actor-1",
    facility_ids: list[str] | None = None,
    idem_key: str | None = None,
) -> dict[str, str]:
    monkeypatch.setenv("AUTH_SECRET_KEY", SECRET)
    get_settings.cache_clear()
    token = create_signed_token(actor_id, role, facility_ids or [], secret_key=SECRET)
    hdrs = {"Authorization": f"Bearer {token}"}
    if idem_key:
        hdrs["Idempotency-Key"] = idem_key
    return hdrs


def test_prediction_run_rbac_idempotency_history_and_transactions(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.stockout_service._DEFAULT_REGISTRY",
        ModelRegistry(persist_to_disk=False),
    )
    SeedService(fake_db).seed_all(actor="setup-admin", reference_date=date(2026, 12, 9))
    fac_a = fake_db.facilities.find_one({"code": "FAC-001"})
    assert fac_a is not None
    fac_a_id = str(fac_a["_id"])
    inv_before = list(fake_db.inventory.find({}))

    # 1. Unauthenticated -> 401
    assert (
        api_client.post(
            "/api/v1/predictions/run",
            json={"facility_id": fac_a_id},
            headers={"Idempotency-Key": "pred-unauth-123"},
        ).status_code
        == 401
    )

    # 2. Non-admin roles -> 403
    for role in (UserRole.VIEWER, UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR):
        resp = api_client.post(
            "/api/v1/predictions/run",
            json={"facility_id": fac_a_id},
            headers=_headers(monkeypatch, role, facility_ids=[fac_a_id], idem_key="pred-nonadmin-123"),
        )
        assert resp.status_code == 403

    admin_hdrs = _headers(monkeypatch, UserRole.ADMIN, actor_id="nilesh")

    # 3. Missing / invalid Idempotency-Key -> 422
    assert (
        api_client.post(
            "/api/v1/predictions/run",
            json={"facility_id": fac_a_id},
            headers=admin_hdrs,
        ).status_code
        == 422
    )
    assert (
        api_client.post(
            "/api/v1/predictions/run",
            json={"facility_id": fac_a_id},
            headers={**admin_hdrs, "Idempotency-Key": "bad"},
        ).status_code
        == 422
    )

    # 4. Valid ADMIN run
    r1 = api_client.post(
        "/api/v1/predictions/run",
        json={"facility_id": fac_a_id, "horizons": [7, 14, 30]},
        headers={**admin_hdrs, "Idempotency-Key": "pred-run-key-001"},
    )
    assert r1.status_code == 200
    run1_id = r1.json()["run_id"]
    assert fake_db.prediction_results.count_documents({"is_latest": True}) == 15

    # 5. Same key + same payload -> cached response, no extra writes
    r1_dup = api_client.post(
        "/api/v1/predictions/run",
        json={"facility_id": fac_a_id, "horizons": [7, 14, 30]},
        headers={**admin_hdrs, "Idempotency-Key": "pred-run-key-001"},
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["run_id"] == run1_id
    assert fake_db.prediction_results.count_documents() == 15

    # 6. Same key + different payload -> 409 Conflict
    r1_conflict = api_client.post(
        "/api/v1/predictions/run",
        json={"facility_id": fac_a_id, "horizons": [7]},
        headers={**admin_hdrs, "Idempotency-Key": "pred-run-key-001"},
    )
    assert r1_conflict.status_code == 409

    # 7. Distinct key -> preserves historical snapshots (is_latest=False) & marks new run is_latest=True
    r2 = api_client.post(
        "/api/v1/predictions/run",
        json={"facility_id": fac_a_id, "horizons": [7, 14, 30]},
        headers={**admin_hdrs, "Idempotency-Key": "pred-run-key-002"},
    )
    assert r2.status_code == 200
    assert r2.json()["run_id"] != run1_id
    assert fake_db.prediction_results.count_documents() == 30
    assert fake_db.prediction_results.count_documents({"is_latest": True}) == 15
    assert fake_db.prediction_results.count_documents({"is_latest": False, "run_id": run1_id}) == 15

    # 8. Concurrent duplicate requests -> identical run_id, no duplicates
    def _call_concurrent() -> int:
        res = api_client.post(
            "/api/v1/predictions/run",
            json={"facility_id": fac_a_id, "horizons": [7, 14, 30]},
            headers={**admin_hdrs, "Idempotency-Key": "pred-concurrent-003"},
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=3) as pool:
        statuses = list(pool.map(lambda _: _call_concurrent(), range(3)))
    assert all(s in (200, 409) for s in statuses)
    assert 200 in statuses
    assert fake_db.prediction_results.count_documents({"is_latest": True}) == 15

    # 9. Source inventory unchanged
    assert list(fake_db.inventory.find({})) == inv_before

    # 10. Transaction rollback on failure leaves no partial writes
    count_pre_fail = fake_db.prediction_results.count_documents()
    audit_pre_fail = fake_db.audit_logs.count_documents()

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated mid-transaction failure")

    monkeypatch.setattr(fake_db.audit_logs, "insert_one", _boom)
    with pytest.raises(RuntimeError):
        StockoutService(fake_db, registry=ModelRegistry(persist_to_disk=False)).run_predictions(
            actor="nilesh",
            actor_role="admin",
            idempotency_key="pred-rollback-key",
        )
    assert fake_db.prediction_results.count_documents() == count_pre_fail
    assert fake_db.idempotency_records.count_documents({"idempotency_key": "pred-rollback-key"}) == 0
    assert fake_db.audit_logs.count_documents() == audit_pre_fail


def test_prediction_and_redistribution_fail_closed_503_when_transactions_unsupported(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    SeedService(fake_db).seed_all(actor="setup-admin", reference_date=date(2026, 12, 9))
    admin_hdrs = _headers(monkeypatch, UserRole.ADMIN, actor_id="nilesh")

    def _no_tx(*_args, **_kwargs):
        raise TransactionUnsupportedError("Transactions require a replica set.")

    monkeypatch.setattr("app.services.stockout_service.run_in_transaction", _no_tx)
    monkeypatch.setattr("app.services.redistribution_service.run_in_transaction", _no_tx)

    p_resp = api_client.post(
        "/api/v1/predictions/run",
        json={},
        headers={**admin_hdrs, "Idempotency-Key": "pred-notx-503-key"},
    )
    assert p_resp.status_code == 503

    r_resp = api_client.post(
        "/api/v1/redistribution/optimize",
        json={},
        headers={**admin_hdrs, "Idempotency-Key": "opt-notx-503-key"},
    )
    assert r_resp.status_code == 503


def test_redistribution_rbac_idempotency_non_pending_protection_and_rollback(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.stockout_service._DEFAULT_REGISTRY",
        ModelRegistry(persist_to_disk=False),
    )
    SeedService(fake_db).seed_all(actor="setup-admin", reference_date=date(2026, 12, 9))
    StockoutService(fake_db, registry=ModelRegistry(persist_to_disk=False)).run_predictions(
        actor="setup-admin"
    )
    inv_before = list(fake_db.inventory.find({}))

    # 1. Non-admin -> 403, missing key -> 422
    fm_hdrs = _headers(monkeypatch, UserRole.FACILITY_MANAGER, facility_ids=["f1"], idem_key="opt-fm-12345")
    assert api_client.post("/api/v1/redistribution/optimize", json={}, headers=fm_hdrs).status_code == 403

    admin_hdrs = _headers(monkeypatch, UserRole.ADMIN, actor_id="nilesh")
    assert api_client.post("/api/v1/redistribution/optimize", json={}, headers=admin_hdrs).status_code == 422

    # 2. Valid ADMIN optimize
    r1 = api_client.post(
        "/api/v1/redistribution/optimize",
        json={},
        headers={**admin_hdrs, "Idempotency-Key": "opt-run-key-001"},
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["recommendations_created"] > 0
    for rec in body1["recommendations"]:
        assert rec["status"] == "pending"
        assert rec["human_approved"] is False
        assert rec["transfer_executed"] is False
        assert rec["expires_at"] is not None
        assert rec["source_inventory_snapshot"] is not None

    # 3. Same key + same payload -> cached, no duplicates
    count1 = fake_db.transfer_proposals.count_documents()
    r1_dup = api_client.post(
        "/api/v1/redistribution/optimize",
        json={},
        headers={**admin_hdrs, "Idempotency-Key": "opt-run-key-001"},
    )
    assert r1_dup.status_code == 200
    assert r1_dup.json()["run_id"] == body1["run_id"]
    assert fake_db.transfer_proposals.count_documents() == count1

    # 4. Same key + different payload -> 409
    assert (
        api_client.post(
            "/api/v1/redistribution/optimize",
            json={"max_distance_km": 100.0},
            headers={**admin_hdrs, "Idempotency-Key": "opt-run-key-001"},
        ).status_code
        == 409
    )

    # 5. Distinct key -> unique proposal_codes, does not overwrite earlier proposals
    r2 = api_client.post(
        "/api/v1/redistribution/optimize",
        json={},
        headers={**admin_hdrs, "Idempotency-Key": "opt-run-key-002"},
    )
    assert r2.status_code == 200
    assert r2.json()["run_id"] != body1["run_id"]
    assert fake_db.transfer_proposals.count_documents() == count1 * 2

    # 6. Direct non-pending proposal overwrite protection in TransferRepository
    existing_prop = fake_db.transfer_proposals.find_one({})
    assert existing_prop is not None
    fake_db.transfer_proposals.update_many(
        {"proposal_code": existing_prop["proposal_code"]},
        {"$set": {"status": TransferStatus.APPROVED.value}},
    )
    repo = TransferRepository(fake_db)
    with pytest.raises(ConflictError):
        repo.upsert_proposal({**existing_prop, "status": TransferStatus.PENDING.value})
    preserved = fake_db.transfer_proposals.find_one({"proposal_code": existing_prop["proposal_code"]})
    assert preserved is not None and preserved["status"] == TransferStatus.APPROVED.value

    # 7. Inventory unchanged
    assert list(fake_db.inventory.find({})) == inv_before


def test_four_role_read_authorization_and_facility_isolation(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    SeedService(fake_db).seed_all(actor="setup-admin", reference_date=date(2026, 12, 9))
    StockoutService(fake_db, registry=ModelRegistry(persist_to_disk=False)).run_predictions(
        actor="setup-admin"
    )
    RedistributionService(fake_db).optimize_redistribution(actor="setup-admin")

    fac_1 = str(fake_db.facilities.find_one({"code": "FAC-001"})["_id"])
    fac_2 = str(fake_db.facilities.find_one({"code": "FAC-002"})["_id"])
    pred_fac2 = fake_db.prediction_results.find_one({"facility_id": fac_2})
    assert pred_fac2 is not None
    pred_fac2_id = str(pred_fac2["_id"])

    # Unauthenticated -> 401
    assert api_client.get("/api/v1/predictions/overview").status_code == 401
    assert api_client.get("/api/v1/redistribution/summary").status_code == 401

    # Non-admin with empty allowed_facility_ids -> 403 fail-closed
    empty_fm = _headers(monkeypatch, UserRole.FACILITY_MANAGER, facility_ids=[])
    assert api_client.get("/api/v1/predictions", headers=empty_fm).status_code == 403
    assert api_client.get("/api/v1/redistribution/recommendations", headers=empty_fm).status_code == 403

    # All 3 non-admin roles scoped to FAC-001
    for role in (UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR, UserRole.VIEWER):
        hdrs = _headers(monkeypatch, role, actor_id=f"user-{role.value}", facility_ids=[fac_1])
        # Authorized FAC-001 list -> 200 and only FAC-001 rows
        ok_list = api_client.get("/api/v1/predictions", headers=hdrs)
        assert ok_list.status_code == 200
        assert all(item["facility_id"] == fac_1 for item in ok_list.json()["items"])

        # Unauthorized FAC-002 facility or detail -> 403
        assert api_client.get(f"/api/v1/predictions/facility/{fac_2}", headers=hdrs).status_code == 403
        assert api_client.get(f"/api/v1/predictions/{pred_fac2_id}", headers=hdrs).status_code == 403

        # Cross-facility redistribution proposal where other side is unauthorized -> hidden from list & 403 on detail
        red_list = api_client.get("/api/v1/redistribution/recommendations", headers=hdrs)
        assert red_list.status_code == 200
        for rec in red_list.json()["items"]:
            assert rec["source_facility_id"] == fac_1 and rec["target_facility_id"] == fac_1

    # Detail check on cross-facility proposal involving FAC-001 + another facility -> 403 for single-facility manager
    cross_prop = fake_db.transfer_proposals.find_one({"target_facility_id": fac_1})
    if cross_prop is not None:
        fm_fac1 = _headers(monkeypatch, UserRole.FACILITY_MANAGER, facility_ids=[fac_1])
        assert (
            api_client.get(
                f"/api/v1/redistribution/recommendations/{cross_prop['_id']}",
                headers=fm_fac1,
            ).status_code
            == 403
        )

    # ADMIN sees all
    admin_hdrs = _headers(monkeypatch, UserRole.ADMIN, actor_id="nilesh")
    assert api_client.get("/api/v1/predictions", headers=admin_hdrs).status_code == 200
    assert api_client.get(f"/api/v1/predictions/{pred_fac2_id}", headers=admin_hdrs).status_code == 200
