"""Phase 8 tests for Medicine Master, Receive Stock, FEFO Outward, Stock Adjustment, Audit History, RBAC, and Idempotency."""

from datetime import date, timedelta
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole
from app.core.config import get_settings
from app.core.rate_limiter import reset_rate_limiter_cache
from app.models.user import UserCreate
from app.services.auth_service import AuthService
from tests.conftest import FakeDatabase
from tests.test_phase5a_assistant import TEST_AUTH_SECRET, _seed_ai_test_data


@pytest.fixture(autouse=True)
def reset_p8_env(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://localhost:27017")
    monkeypatch.setenv("AUTH_SECRET_KEY", TEST_AUTH_SECRET)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    reset_rate_limiter_cache()
    yield
    get_settings.cache_clear()
    reset_rate_limiter_cache()


def _provision_and_login(client: TestClient, db: FakeDatabase, fac1: str) -> dict[str, str]:
    svc = AuthService(db)
    svc.create_user(
        UserCreate(
            username="p8_admin",
            email="p8_admin@medsupply.local",
            role=UserRole.ADMIN,
            password="StrongAdminPassword!123",
        )
    )
    svc.create_user(
        UserCreate(
            username="p8_inv_op",
            email="p8_inv_op@medsupply.local",
            role=UserRole.INVENTORY_OPERATOR,
            allowed_facility_ids=[fac1],
            password="StrongInvPassword!123",
        )
    )
    svc.create_user(
        UserCreate(
            username="p8_fac_mgr",
            email="p8_fac_mgr@medsupply.local",
            role=UserRole.FACILITY_MANAGER,
            allowed_facility_ids=[fac1],
            password="StrongMgrPassword!123",
        )
    )
    svc.create_user(
        UserCreate(
            username="p8_viewer",
            email="p8_viewer@medsupply.local",
            role=UserRole.VIEWER,
            allowed_facility_ids=[fac1],
            password="StrongViewerPassword!123",
        )
    )
    return {"admin": "p8_admin", "inv": "p8_inv_op", "mgr": "p8_fac_mgr", "viewer": "p8_viewer"}


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"identifier": username, "password": password})
    assert resp.status_code == 200, resp.text
    return client.cookies.get("medsupply_csrf") or ""


def test_medicine_master_crud_duplicate_and_rbac(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    _provision_and_login(api_client, fake_db, ids["fac_1"])

    # Viewer cannot add medicine
    v_csrf = _login(api_client, "p8_viewer", "StrongViewerPassword!123")
    med_payload = {
        "sku": "para-500",
        "name": "Paracetamol 500 mg",
        "generic_name": "Acetaminophen",
        "category": "analgesic",
        "dosage_form": "Tablet",
        "strength": "500 mg",
        "unit": "Tablets",
        "manufacturer": "Cipla Pharma",
        "safety_stock": 200,
        "reorder_threshold": 400,
        "description": "Essential antipyretic and analgesic",
    }
    assert (
        api_client.post("/api/v1/medicines", headers={"X-CSRF-Token": v_csrf}, json=med_payload).status_code
        == 403
    )

    # Admin creates medicine (SKU normalized to uppercase, labeled OPERATIONAL)
    api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": v_csrf})
    a_csrf = _login(api_client, "p8_admin", "StrongAdminPassword!123")
    create_resp = api_client.post("/api/v1/medicines", headers={"X-CSRF-Token": a_csrf}, json=med_payload)
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    assert created["sku"] == "PARA-500"
    assert created["data_label"] == "OPERATIONAL"
    assert created["is_simulated"] is False

    # Duplicate SKU rejected with 409
    dup_resp = api_client.post("/api/v1/medicines", headers={"X-CSRF-Token": a_csrf}, json=med_payload)
    assert dup_resp.status_code == 409

    # Edit medicine and search
    upd_resp = api_client.put(
        f"/api/v1/medicines/{created['id']}",
        headers={"X-CSRF-Token": a_csrf},
        json={"safety_stock": 250, "manufacturer": "Cipla Healthcare"},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["safety_stock"] == 250

    search_resp = api_client.get("/api/v1/medicines?search=Paracetamol")
    assert search_resp.status_code == 200
    assert any(m["id"] == created["id"] for m in search_resp.json()["items"])


def test_receive_1000_paracetamol_multiple_batches_fefo_outward_adjust_and_idempotency(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    _provision_and_login(api_client, fake_db, ids["fac_1"])

    a_csrf = _login(api_client, "p8_admin", "StrongAdminPassword!123")
    med = api_client.post(
        "/api/v1/medicines",
        headers={"X-CSRF-Token": a_csrf},
        json={
            "sku": "PARA-500-OP",
            "name": "Paracetamol 500 mg",
            "generic_name": "Acetaminophen",
            "category": "analgesic",
            "dosage_form": "Tablet",
            "strength": "500 mg",
            "unit": "Tablets",
            "safety_stock": 100,
            "reorder_threshold": 200,
        },
    ).json()
    api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": a_csrf})

    # Inventory operator receives 1,000 tablets in BATCH-EARLY (expires in 60 days)
    inv_csrf = _login(api_client, "p8_inv_op", "StrongInvPassword!123")
    today = date.today()
    early_payload = {
        "facility_id": ids["fac_1"],
        "medicine_id": med["id"],
        "batch_number": "BATCH-EARLY",
        "quantity_received": 1000,
        "unit": "Tablets",
        "manufacture_date": (today - timedelta(days=30)).isoformat(),
        "expiry_date": (today + timedelta(days=60)).isoformat(),
        "supplier": "MedCorp Distributors",
        "purchase_order_reference": "PO-8001",
        "invoice_number": "INV-8001",
        "unit_purchase_price": 0.05,
        "received_date": today.isoformat(),
        "remarks": "Initial operational stock",
    }
    rec_1 = api_client.post(
        "/api/v1/inventory/receive",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "rcv-para-1"},
        json=early_payload,
    )
    assert rec_1.status_code == 201, rec_1.text
    assert rec_1.json()["inventory_on_hand"] == 1000

    # Idempotent retry returns same result without doubling stock
    rec_retry = api_client.post(
        "/api/v1/inventory/receive",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "rcv-para-1"},
        json=early_payload,
    )
    assert rec_retry.status_code == 201
    assert rec_retry.json()["inventory_on_hand"] == 1000

    # Idempotency conflict with different payload returns 409
    rec_conflict = api_client.post(
        "/api/v1/inventory/receive",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "rcv-para-1"},
        json={**early_payload, "quantity_received": 500},
    )
    assert rec_conflict.status_code == 409

    # Facility isolation: inventory operator cannot receive stock for fac_2
    other_fac = api_client.post(
        "/api/v1/inventory/receive",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "rcv-other-fac"},
        json={**early_payload, "facility_id": ids["fac_2"]},
    )
    assert other_fac.status_code == 403

    # Receive second batch BATCH-LATE (expires in 240 days, 500 tablets)
    rec_2 = api_client.post(
        "/api/v1/inventory/receive",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "rcv-para-2"},
        json={
            **early_payload,
            "batch_number": "BATCH-LATE",
            "quantity_received": 500,
            "expiry_date": (today + timedelta(days=240)).isoformat(),
        },
    )
    assert rec_2.status_code == 201
    assert rec_2.json()["inventory_on_hand"] == 1500

    # FEFO Outward of 1,200 tablets: consumes all 1,000 from BATCH-EARLY + 200 from BATCH-LATE
    out_resp = api_client.post(
        "/api/v1/inventory/outward",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "out-para-1"},
        json={
            "facility_id": ids["fac_1"],
            "medicine_id": med["id"],
            "use_fefo": True,
            "quantity_issued": 1200,
            "issue_date": today.isoformat(),
            "issue_type": "DEPARTMENT_ISSUE",
            "reference_number": "DEPT-WARD-3",
            "remarks": "Ward 3 replenishment",
        },
    )
    assert out_resp.status_code == 200, out_resp.text
    out_body = out_resp.json()
    assert out_body["inventory_on_hand"] == 300
    assert [m["batch_number"] for m in out_body["movements"]] == ["BATCH-EARLY", "BATCH-LATE"]
    assert [m["quantity_changed"] for m in out_body["movements"]] == [-1000, -200]

    # Negative stock prevention
    over_out = api_client.post(
        "/api/v1/inventory/outward",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "out-over"},
        json={
            "facility_id": ids["fac_1"],
            "medicine_id": med["id"],
            "use_fefo": True,
            "quantity_issued": 999,
            "issue_date": today.isoformat(),
            "issue_type": "AUTHORIZED_USAGE",
            "reference_number": "OVER-1",
        },
    )
    assert over_out.status_code == 422

    # Inventory operator cannot adjust stock (403)
    late_batch_id = out_body["movements"][1]["batch_id"]
    op_adj = api_client.post(
        "/api/v1/inventory/adjust",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "adj-op-fail"},
        json={
            "facility_id": ids["fac_1"],
            "medicine_id": med["id"],
            "batch_id": late_batch_id,
            "counted_quantity": 290,
            "reason": "Damaged blister pack",
            "supporting_reference": "COUNT-01",
        },
    )
    assert op_adj.status_code == 403

    # Facility manager CAN adjust stock for assigned facility
    api_client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": inv_csrf})
    mgr_csrf = _login(api_client, "p8_fac_mgr", "StrongMgrPassword!123")
    adj_resp = api_client.post(
        "/api/v1/inventory/adjust",
        headers={"X-CSRF-Token": mgr_csrf, "Idempotency-Key": "adj-mgr-1"},
        json={
            "facility_id": ids["fac_1"],
            "medicine_id": med["id"],
            "batch_id": late_batch_id,
            "counted_quantity": 285,
            "reason": "Physical cycle count variance",
            "supporting_reference": "CYCLE-2026-12",
        },
    )
    assert adj_resp.status_code == 200, adj_resp.text
    assert adj_resp.json()["inventory_on_hand"] == 285
    assert adj_resp.json()["movements"][0]["previous_quantity"] == 300
    assert adj_resp.json()["movements"][0]["quantity_changed"] == -15
    assert adj_resp.json()["movements"][0]["new_quantity"] == 285

    # Movement history filters & append-only verification
    hist_resp = api_client.get(f"/api/v1/inventory/movements?medicine_id={med['id']}")
    assert hist_resp.status_code == 200
    assert hist_resp.json()["total"] == 5  # 2 inward + 2 outward + 1 adjustment

    adj_only = api_client.get(f"/api/v1/inventory/movements?medicine_id={med['id']}&movement_type=ADJUSTMENT")
    assert adj_only.status_code == 200
    assert adj_only.json()["total"] == 1

    # Dashboard & Inventory reflect updated operational stock while SIMULATED data remains intact
    inv_list = api_client.get(f"/api/v1/inventory?facility_id={ids['fac_1']}&medicine_id={med['id']}")
    assert inv_list.status_code == 200
    assert inv_list.json()["items"][0]["quantity_on_hand"] == 285
    assert api_client.get(f"/api/v1/analytics/inventory/{ids['fac_1']}").status_code == 200


def test_expired_batch_cannot_be_issued_and_concurrent_version_conflict(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    _provision_and_login(api_client, fake_db, ids["fac_1"])
    inv_csrf = _login(api_client, "p8_inv_op", "StrongInvPassword!123")

    today = date.today()
    # Insert an expired batch directly in fake_db for fac_1
    inv_doc = fake_db.inventory.find_one({"facility_id": ids["fac_1"]})
    assert inv_doc is not None
    med_id = inv_doc["medicine_id"]
    expired_batch = fake_db.expiry_batches.insert_one(
        {
            "batch_number": "EXP-TEST-01",
            "facility_id": ids["fac_1"],
            "medicine_id": med_id,
            "inventory_id": str(inv_doc["_id"]),
            "quantity": 50,
            "reserved_quantity": 0,
            "manufacture_date": (today - timedelta(days=400)).isoformat(),
            "expiry_date": (today - timedelta(days=5)).isoformat(),
            "unit_cost": 1.0,
            "status": "expired",
            "version": 1,
        }
    )
    out_exp = api_client.post(
        "/api/v1/inventory/outward",
        headers={"X-CSRF-Token": inv_csrf, "Idempotency-Key": "out-exp-block"},
        json={
            "facility_id": ids["fac_1"],
            "medicine_id": med_id,
            "batch_id": str(expired_batch.inserted_id),
            "use_fefo": False,
            "quantity_issued": 5,
            "issue_date": today.isoformat(),
            "issue_type": "AUTHORIZED_USAGE",
            "reference_number": "REF-EXP-1",
        },
    )
    assert out_exp.status_code == 422
    assert "expired" in out_exp.json()["error"]["message"].lower()

    # Optimistic concurrency version check
    from app.repositories.inventory_repository import InventoryRepository

    inv_repo = InventoryRepository(fake_db)
    updated_v2 = inv_repo.update_quantities(str(inv_doc["_id"]), 100, 0, expected_version=1)
    assert updated_v2 is not None
    stale_attempt = inv_repo.update_quantities(str(inv_doc["_id"]), 90, 0, expected_version=1)
    assert stale_attempt is None


def test_expiry_batches_preserve_simulated_operational_and_fallback_data_labels(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    ids = _seed_ai_test_data(fake_db)
    _provision_and_login(api_client, fake_db, ids["fac_1"])
    a_csrf = _login(api_client, "p8_admin", "StrongAdminPassword!123")

    today = date.today()
    inv_doc = fake_db.inventory.find_one({"facility_id": ids["fac_1"]})
    assert inv_doc is not None
    med_id = inv_doc["medicine_id"]

    # 1. Operational batch via Receive Stock
    rec_resp = api_client.post(
        "/api/v1/inventory/receive",
        headers={"X-CSRF-Token": a_csrf, "Idempotency-Key": "lbl-op-1"},
        json={
            "facility_id": ids["fac_1"],
            "medicine_id": med_id,
            "batch_number": "BATCH-LBL-OP",
            "quantity_received": 100,
            "manufacture_date": (today - timedelta(days=10)).isoformat(),
            "expiry_date": (today + timedelta(days=180)).isoformat(),
            "supplier": "Op Supplier",
            "unit_purchase_price": 1.0,
            "received_date": today.isoformat(),
        },
    )
    assert rec_resp.status_code == 201

    # 2. Legacy batch missing data_label -> fallback to SIMULATED
    fake_db.expiry_batches.insert_one(
        {
            "batch_number": "BATCH-LBL-LEGACY",
            "facility_id": ids["fac_1"],
            "medicine_id": med_id,
            "inventory_id": str(inv_doc["_id"]),
            "quantity": 40,
            "reserved_quantity": 0,
            "manufacture_date": (today - timedelta(days=20)).isoformat(),
            "expiry_date": (today + timedelta(days=120)).isoformat(),
            "unit_cost": 1.0,
            "status": "active",
        }
    )

    batches_resp = api_client.get(f"/api/v1/expiry/batches?facility_id={ids['fac_1']}&page_size=50")
    assert batches_resp.status_code == 200
    by_num = {b["batch_number"]: b for b in batches_resp.json()["items"]}

    assert by_num["BATCH-LBL-OP"]["data_label"] == "OPERATIONAL"
    assert by_num["BATCH-LBL-OP"]["is_simulated"] is False
    assert by_num["BATCH-LBL-LEGACY"]["data_label"] == "SIMULATED"
    assert by_num["BATCH-LBL-LEGACY"]["is_simulated"] is True
    # Seeded SIMULATED batches remain SIMULATED
    sim_batches = [b for b in batches_resp.json()["items"] if b["batch_number"] not in {"BATCH-LBL-OP", "BATCH-LBL-LEGACY"}]
    assert len(sim_batches) >= 1
    assert all(b["data_label"] == "SIMULATED" for b in sim_batches)


def test_transaction_reads_use_active_session_and_rollback_leaves_no_partial_writes(
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.auth import AuthenticatedPrincipal
    from app.models.inventory import IssueType, ReceiveStockRequest, StockAdjustmentRequest, StockOutwardRequest
    from app.services.inventory_transaction_service import InventoryTransactionService

    ids = _seed_ai_test_data(fake_db)
    svc = InventoryTransactionService(fake_db)
    principal = AuthenticatedPrincipal(actor_id="p8-admin", role=UserRole.ADMIN, allowed_facility_ids=())
    inv_doc = fake_db.inventory.find_one({"facility_id": ids["fac_1"]})
    assert inv_doc is not None
    med_id = inv_doc["medicine_id"]

    recorded_sessions: list[tuple[str, object]] = []
    orig_get_inv = svc.inventory_repo.get_by_facility_and_medicine
    orig_list_fefo = svc.expiry_repo.list_all_fefo
    orig_get_batch = svc.expiry_repo.get_by_id

    def spy_get_inv(facility_id, medicine_id, session=None):
        recorded_sessions.append(("get_by_facility_and_medicine", session))
        return orig_get_inv(facility_id, medicine_id, session=session)

    def spy_list_fefo(**kwargs):
        recorded_sessions.append(("list_all_fefo", kwargs.get("session")))
        return orig_list_fefo(**kwargs)

    def spy_get_batch(entity_id, session=None):
        recorded_sessions.append(("get_by_id", session))
        return orig_get_batch(entity_id, session=session)

    monkeypatch.setattr(svc.inventory_repo, "get_by_facility_and_medicine", spy_get_inv)
    monkeypatch.setattr(svc.expiry_repo, "list_all_fefo", spy_list_fefo)
    monkeypatch.setattr(svc.expiry_repo, "get_by_id", spy_get_batch)

    today = date.today()
    rec = svc.receive_stock(
        ReceiveStockRequest(
            facility_id=ids["fac_1"],
            medicine_id=med_id,
            batch_number="BATCH-SESS-01",
            quantity_received=100,
            manufacture_date=today - timedelta(days=5),
            expiry_date=today + timedelta(days=90),
            supplier="Session Supplier",
            unit_purchase_price=1.0,
            received_date=today,
        ),
        principal=principal,
        idempotency_key="sess-rcv-1",
    )
    batch_id = rec.movements[0].batch_id
    assert batch_id is not None

    svc.issue_stock(
        StockOutwardRequest(
            facility_id=ids["fac_1"],
            medicine_id=med_id,
            use_fefo=True,
            quantity_issued=10,
            issue_date=today,
            issue_type=IssueType.AUTHORIZED_USAGE,
            reference_number="SESS-OUT-1",
        ),
        principal=principal,
        idempotency_key="sess-out-1",
    )

    svc.adjust_stock(
        StockAdjustmentRequest(
            facility_id=ids["fac_1"],
            medicine_id=med_id,
            batch_id=batch_id,
            counted_quantity=85,
            reason="Session verification adjustment",
            supporting_reference="SESS-ADJ-1",
        ),
        principal=principal,
        idempotency_key="sess-adj-1",
    )

    assert len(recorded_sessions) >= 5
    assert all(sess is not None for _, sess in recorded_sessions)

    # Verify rollback leaves no partial writes when an error occurs mid-transaction
    inv_before = orig_get_inv(ids["fac_1"], med_id)["quantity_on_hand"]
    mv_before = fake_db.inventory_movements.count_documents({})

    def boom(*_args, **_kwargs):
        raise RuntimeError("Simulated mid-transaction failure")

    monkeypatch.setattr(svc.audit_service, "record_action", boom)
    with pytest.raises(RuntimeError, match="Simulated mid-transaction failure"):
        svc.receive_stock(
            ReceiveStockRequest(
                facility_id=ids["fac_1"],
                medicine_id=med_id,
                batch_number="BATCH-ROLLBACK-01",
                quantity_received=50,
                manufacture_date=today - timedelta(days=5),
                expiry_date=today + timedelta(days=90),
                supplier="Rollback Supplier",
                unit_purchase_price=1.0,
                received_date=today,
            ),
            principal=principal,
            idempotency_key="sess-rb-1",
        )

    assert orig_get_inv(ids["fac_1"], med_id)["quantity_on_hand"] == inv_before
    assert fake_db.inventory_movements.count_documents({}) == mv_before
    assert fake_db.expiry_batches.find_one({"batch_number": "BATCH-ROLLBACK-01"}) is None
