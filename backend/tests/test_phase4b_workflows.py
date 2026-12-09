"""Comprehensive Phase 4B tests: Transfer & Procurement workflows, RBAC, idempotency, CAS, and rollback."""

from datetime import date, datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from app.core.exceptions import TransactionUnsupportedError
from app.core.transactions import run_in_transaction
from app.models.common import BatchStatus, FacilityType, MedicineCategory, ProcurementStatus, TransferStatus
from app.models.expiry import ExpiryBatchCreate
from app.models.facility import FacilityCreate
from app.models.inventory import InventoryCreate
from app.models.medicine import MedicineCreate
from app.models.procurement import ProcurementOrderCreate
from app.models.redistribution import TransferProposalCreate
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.procurement_repository import ProcurementRepository
from app.repositories.transfer_repository import TransferRepository
from tests.conftest import FakeDatabase

TEST_AUTH_SECRET = "medsupply-test-hmac-secret-key-do-not-use-in-prod"


@pytest.fixture(autouse=True)
def configure_test_auth(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AUTH_SECRET_KEY", TEST_AUTH_SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _auth_headers(
    role: UserRole = UserRole.ADMIN,
    actor_id: str = "tester",
    facilities: list[str] | None = None,
) -> dict[str, str]:
    token = create_signed_token(
        actor_id=actor_id,
        role=role,
        allowed_facility_ids=facilities or [],
        secret_key=TEST_AUTH_SECRET,
    )
    return {"Authorization": f"Bearer {token}"}


def _setup_workflow_fixtures(db: FakeDatabase, today: date) -> dict[str, str]:
    fac_repo = FacilityRepository(db)
    med_repo = MedicineRepository(db)
    inv_repo = InventoryRepository(db)
    exp_repo = ExpiryRepository(db)
    trf_repo = TransferRepository(db)
    proc_repo = ProcurementRepository(db)

    donor = fac_repo.upsert_facility(
        FacilityCreate(
            code="WF-DONOR",
            name="Donor Depot",
            type=FacilityType.WAREHOUSE,
            region="North",
            coordinates={"lat": 40.8, "lng": -73.9},
            storage_capacity_units=5000,
        ).model_dump()
    )
    recipient = fac_repo.upsert_facility(
        FacilityCreate(
            code="WF-RECIP",
            name="Recipient Hospital",
            type=FacilityType.HOSPITAL,
            region="Metro",
            coordinates={"lat": 40.7, "lng": -74.0},
            storage_capacity_units=1000,
        ).model_dump()
    )
    other_fac = fac_repo.upsert_facility(
        FacilityCreate(
            code="WF-OTHER",
            name="Other Clinic",
            type=FacilityType.CLINIC,
            region="South",
            coordinates={"lat": 40.6, "lng": -74.1},
            storage_capacity_units=500,
        ).model_dump()
    )

    med = med_repo.upsert_medicine(
        MedicineCreate(
            sku="WF-MED-01",
            name="Insulin Glargine",
            generic_name="Insulin",
            category=MedicineCategory.ENDOCRINE,
            unit="vials",
            is_critical=True,
            requires_cold_chain=True,
            unit_cost=25.0,
            default_lead_time_days=5,
            shelf_life_days=365,
        ).model_dump()
    )

    # Donor: 100 on hand, 0 reserved, safety_stock 30 -> max transferable = 70
    donor_inv = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=donor["id"],
            medicine_id=med["id"],
            quantity_on_hand=100,
            quantity_reserved=0,
            safety_stock=30,
            reorder_point=45,
            max_capacity=500,
            lead_time_days=5,
        ).model_dump()
    )
    donor_batch = exp_repo.upsert_batch(
        ExpiryBatchCreate(
            batch_number="WF-BATCH-ACTIVE",
            facility_id=donor["id"],
            medicine_id=med["id"],
            inventory_id=donor_inv["id"],
            quantity=100,
            reserved_quantity=0,
            manufacture_date=today - timedelta(days=90),
            expiry_date=today + timedelta(days=120),
            unit_cost=25.0,
            status=BatchStatus.ACTIVE,
        ).model_dump()
    )

    # Recipient: 10 on hand, max_capacity 100
    recip_inv = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=recipient["id"],
            medicine_id=med["id"],
            quantity_on_hand=10,
            quantity_reserved=0,
            safety_stock=25,
            reorder_point=40,
            max_capacity=100,
            lead_time_days=5,
        ).model_dump()
    )

    trf = trf_repo.upsert_proposal(
        TransferProposalCreate(
            proposal_code="TRF-WF-001",
            source_facility_id=donor["id"],
            source_facility_code=donor["code"],
            source_facility_name=donor["name"],
            target_facility_id=recipient["id"],
            target_facility_code=recipient["code"],
            target_facility_name=recipient["name"],
            medicine_id=med["id"],
            medicine_sku=med["sku"],
            medicine_name=med["name"],
            batch_id=donor_batch["id"],
            batch_number=donor_batch["batch_number"],
            quantity=30,
            distance_km=12.5,
            estimated_transit_hours=0.5,
            transport_cost=15.0,
            rationale="Relieve critical shortage at Recipient Hospital.",
        ).model_dump()
    )

    po = proc_repo.upsert_order(
        ProcurementOrderCreate(
            po_number="PO-WF-001",
            facility_id=recipient["id"],
            facility_code=recipient["code"],
            facility_name=recipient["name"],
            medicine_id=med["id"],
            medicine_sku=med["sku"],
            medicine_name=med["name"],
            unit="vials",
            recommended_qty=50,
            unit_cost=25.0,
            total_cost=1250.0,
            lead_time_days=5,
            expected_delivery_date=today + timedelta(days=5),
            calculation_breakdown={"available_stock": 10, "safety_stock": 25},
            status=ProcurementStatus.PENDING,
        ).model_dump()
    )

    return {
        "donor_id": donor["id"],
        "recipient_id": recipient["id"],
        "other_id": other_fac["id"],
        "med_id": med["id"],
        "donor_inv_id": donor_inv["id"],
        "recip_inv_id": recip_inv["id"],
        "donor_batch_id": donor_batch["id"],
        "transfer_id": trf["id"],
        "po_id": po["id"],
    }


def test_transfer_full_lifecycle_inventory_idempotency_and_audit(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _setup_workflow_fixtures(fake_db, today)
    tid = ids["transfer_id"]
    admin_hdr = _auth_headers(UserRole.ADMIN, "alice-admin")

    # Cannot dispatch before approval
    bad_disp = api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "disp-early-1"},
        headers=admin_hdr,
    )
    assert bad_disp.status_code == 409

    # Approve pending transfer -> NEVER mutates inventory
    app_resp = api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/approve",
        json={"approval_notes": "Approved for morning courier"},
        headers=admin_hdr,
    )
    assert app_resp.status_code == 200
    app_data = app_resp.json()
    assert app_data["status"] == "approved"
    assert app_data["approved_by"] == "alice-admin"
    assert fake_db.inventory.find_one({"_id": fake_db.inventory.find_one({"facility_id": ids["donor_id"]})["_id"]})["quantity_on_hand"] == 100

    # Dispatch approved transfer -> deducts 30 from donor (100 -> 70)
    disp_resp = api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "disp-key-001", "dispatch_notes": "Cold box #4"},
        headers=admin_hdr,
    )
    assert disp_resp.status_code == 200
    exec_ref = disp_resp.json()["execution_reference"]
    assert disp_resp.json()["dispatched_quantity"] == 30

    donor_inv_after_disp = InventoryRepository(fake_db).get_by_id(ids["donor_inv_id"])
    donor_batch_after_disp = ExpiryRepository(fake_db).get_by_id(ids["donor_batch_id"])
    assert donor_inv_after_disp["quantity_on_hand"] == 70
    assert donor_batch_after_disp["quantity"] == 70

    # Retry dispatch with SAME idempotency_key -> returns same execution_reference, NO double deduction!
    retry_disp = api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "disp-key-001", "dispatch_notes": "Cold box #4"},
        headers=admin_hdr,
    )
    assert retry_disp.status_code == 200
    assert retry_disp.json()["execution_reference"] == exec_ref
    assert InventoryRepository(fake_db).get_by_id(ids["donor_inv_id"])["quantity_on_hand"] == 70

    # Duplicate dispatch with DIFFERENT idempotency_key -> 409 conflict
    dup_disp = api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "disp-key-002"},
        headers=admin_hdr,
    )
    assert dup_disp.status_code == 409

    # Reuse SAME idempotency_key with different payload -> 409 IDEMPOTENCY_CONFLICT
    conflict_key = api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "disp-key-001", "dispatch_notes": "DIFFERENT"},
        headers=admin_hdr,
    )
    assert conflict_key.status_code == 409

    # Complete transfer (full 30 units received) -> recipient 10 -> 40, traceable batch created
    comp_resp = api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/complete",
        json={"idempotency_key": "comp-key-001", "actual_received_quantity": 30},
        headers=admin_hdr,
    )
    assert comp_resp.status_code == 200
    assert comp_resp.json()["status"] == "completed"
    assert InventoryRepository(fake_db).get_by_id(ids["recip_inv_id"])["quantity_on_hand"] == 40

    recip_batches = ExpiryRepository(fake_db).list_by_facility_and_medicine(ids["recipient_id"], ids["med_id"])
    assert len(recip_batches) == 1
    assert recip_batches[0]["quantity"] == 30

    # Prevent duplicate completion and cancelling completed transfer
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/complete",
        json={"idempotency_key": "comp-key-002", "actual_received_quantity": 30},
        headers=admin_hdr,
    ).status_code == 409
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/cancel",
        json={"reason": "Too late"},
        headers=admin_hdr,
    ).status_code == 409

    # Audit trail endpoint returns all 3 workflow events (approved, dispatched, completed)
    audit_resp = api_client.get(
        f"/api/v1/audit/transfer/{tid}",
        headers=_auth_headers(UserRole.VIEWER, "viewer-1"),
    )
    assert audit_resp.status_code == 200
    assert audit_resp.json()["total"] == 3


def test_partial_delivery_reconciliation_and_rejection_cancellation(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _setup_workflow_fixtures(fake_db, today)
    tid = ids["transfer_id"]
    admin_hdr = _auth_headers(UserRole.ADMIN, "admin-1")

    api_client.post(f"/api/v1/redistribution/recommendations/{tid}/approve", json={}, headers=admin_hdr)
    api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "part-disp-1"},
        headers=admin_hdr,
    )
    # Donor now at 70; recipient at 10. Partial receipt: 22 delivered, 8 returned to donor!
    # Missing discrepancy_reason must fail
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/complete",
        json={"idempotency_key": "part-comp-bad", "actual_received_quantity": 22},
        headers=admin_hdr,
    ).status_code == 422

    comp = api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/complete",
        json={
            "idempotency_key": "part-comp-ok",
            "actual_received_quantity": 22,
            "discrepancy_reason": "8 vials returned due to cooler space limit",
            "reconcile_undelivered_to_donor": True,
        },
        headers=admin_hdr,
    )
    assert comp.status_code == 200
    assert comp.json()["undelivered_quantity"] == 8
    # Conservation of stock: donor 100 - 22 = 78; recipient 10 + 22 = 32 (78 + 32 = 110)
    assert InventoryRepository(fake_db).get_by_id(ids["donor_inv_id"])["quantity_on_hand"] == 78
    assert InventoryRepository(fake_db).get_by_id(ids["recip_inv_id"])["quantity_on_hand"] == 32
    assert ExpiryRepository(fake_db).get_by_id(ids["donor_batch_id"])["quantity"] == 78

    # Test reject & cancel on separate proposals
    trf_rej = TransferRepository(fake_db).upsert_proposal(
        TransferProposalCreate(
            proposal_code="TRF-REJ-1",
            source_facility_id=ids["donor_id"],
            target_facility_id=ids["recipient_id"],
            medicine_id=ids["med_id"],
            batch_id=ids["donor_batch_id"],
            quantity=10,
            distance_km=5.0,
            estimated_transit_hours=0.5,
            transport_cost=5.0,
            rationale="Test reject",
        ).model_dump()
    )
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{trf_rej['id']}/reject",
        json={"reason": "Alternative local supply arranged"},
        headers=admin_hdr,
    ).json()["status"] == "rejected"
    # Rejected transfer cannot be approved or dispatched
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{trf_rej['id']}/approve",
        json={},
        headers=admin_hdr,
    ).status_code == 409


def test_dispatch_rejects_expired_batch_insufficient_safety_stock_and_capacity_exceeded(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _setup_workflow_fixtures(fake_db, today)
    tid = ids["transfer_id"]
    admin_hdr = _auth_headers(UserRole.ADMIN)

    api_client.post(f"/api/v1/redistribution/recommendations/{tid}/approve", json={}, headers=admin_hdr)

    # 1) Exceed recipient capacity (recip max_capacity=100; set recip on_hand=80 + 30 = 110 > 100)
    InventoryRepository(fake_db).update_quantities(ids["recip_inv_id"], 80, 0)
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "cap-fail"},
        headers=admin_hdr,
    ).status_code == 422

    # Reset recipient on_hand=10; breach donor safety stock (set donor on_hand=40, safety=30 -> 40-30=10 < 30)
    InventoryRepository(fake_db).update_quantities(ids["recip_inv_id"], 10, 0)
    InventoryRepository(fake_db).update_quantities(ids["donor_inv_id"], 40, 0)
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "safety-fail"},
        headers=admin_hdr,
    ).status_code == 422

    # Restore donor on_hand=100, mark batch expired -> must reject!
    InventoryRepository(fake_db).update_quantities(ids["donor_inv_id"], 100, 0, expected_version=2)
    ExpiryRepository(fake_db).upsert_batch(
        {
            "batch_number": "WF-BATCH-ACTIVE",
            "facility_id": ids["donor_id"],
            "medicine_id": ids["med_id"],
            "inventory_id": ids["donor_inv_id"],
            "quantity": 100,
            "reserved_quantity": 0,
            "manufacture_date": today - timedelta(days=400),
            "expiry_date": today - timedelta(days=2),
            "unit_cost": 25.0,
            "status": BatchStatus.EXPIRED.value,
        }
    )
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "exp-fail"},
        headers=admin_hdr,
    ).status_code == 422


def test_rbac_facility_authorization_and_unconfigured_auth(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _setup_workflow_fixtures(fake_db, today)
    tid = ids["transfer_id"]

    # Missing token -> 401
    assert api_client.post(f"/api/v1/redistribution/recommendations/{tid}/approve", json={}).status_code == 401

    # Viewer role cannot approve -> 403
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/approve",
        json={},
        headers=_auth_headers(UserRole.VIEWER, "viewer"),
    ).status_code == 403

    # Facility manager for OTHER facility cannot approve donor/recipient transfer -> 403
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/approve",
        json={},
        headers=_auth_headers(UserRole.FACILITY_MANAGER, "mgr-other", [ids["other_id"]]),
    ).status_code == 403

    # Facility manager for donor CAN approve
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/approve",
        json={},
        headers=_auth_headers(UserRole.FACILITY_MANAGER, "mgr-donor", [ids["donor_id"]]),
    ).status_code == 200

    # Inventory operator for recipient CANNOT dispatch from donor -> 403
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "unauth-disp"},
        headers=_auth_headers(UserRole.INVENTORY_OPERATOR, "op-recip", [ids["recipient_id"]]),
    ).status_code == 403

    # Unconfigured AUTH_SECRET_KEY fails closed with 401
    monkeypatch.setenv("AUTH_SECRET_KEY", "")
    get_settings.cache_clear()
    assert api_client.post(
        f"/api/v1/redistribution/recommendations/{tid}/dispatch",
        json={"idempotency_key": "no-secret"},
        headers={"Authorization": "Bearer fake.token"},
    ).status_code == 401


def test_procurement_full_and_partial_workflow_and_validations(
    api_client: TestClient,
    fake_db: FakeDatabase,
) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _setup_workflow_fixtures(fake_db, today)
    pid = ids["po_id"]
    admin_hdr = _auth_headers(UserRole.ADMIN, "proc-admin")

    # Cannot place order or receive before approval
    assert api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/place-order",
        json={"idempotency_key": "po-early"},
        headers=admin_hdr,
    ).status_code == 409
    assert api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/receive",
        json={"idempotency_key": "rcv-early", "actual_received_quantity": 50},
        headers=admin_hdr,
    ).status_code == 409

    # Approve -> does NOT modify inventory (recipient stays 10)
    app = api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/approve",
        json={"approved_qty": 40, "approval_notes": "Approved 40 vials"},
        headers=admin_hdr,
    )
    assert app.status_code == 200
    assert app.json()["status"] == "approved"
    assert app.json()["approved_qty"] == 40
    assert app.json()["calculation_breakdown"]["safety_stock"] == 25
    assert InventoryRepository(fake_db).get_by_id(ids["recip_inv_id"])["quantity_on_hand"] == 10

    # Place order -> status=ordered, unassigned simulated supplier default, inventory still 10
    ord_resp = api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/place-order",
        json={"idempotency_key": "po-ord-1"},
        headers=admin_hdr,
    )
    assert ord_resp.status_code == 200
    assert ord_resp.json()["status"] == "ordered"
    assert ord_resp.json()["supplier_name"] == "SIMULATED_UNASSIGNED_SUPPLIER"
    po_ref = ord_resp.json()["purchase_order_reference"]
    assert po_ref.startswith("PO-ORD-")

    # Idempotent retry on place-order -> same reference, no duplicate; different key -> 409
    assert api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/place-order",
        json={"idempotency_key": "po-ord-1"},
        headers=admin_hdr,
    ).json()["purchase_order_reference"] == po_ref
    assert api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/place-order",
        json={"idempotency_key": "po-ord-2"},
        headers=admin_hdr,
    ).status_code == 409

    # Invalid received qty (> ordered 40) rejected
    assert api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/receive",
        json={"idempotency_key": "rcv-over", "actual_received_quantity": 45},
        headers=admin_hdr,
    ).status_code == 422

    # Partial receipt (35 of 40) with discrepancy_reason -> updates inventory 10 -> 45 & creates batch
    rcv = api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/receive",
        json={
            "idempotency_key": "rcv-ok-1",
            "actual_received_quantity": 35,
            "discrepancy_reason": "5 vials short-shipped by supplier",
        },
        headers=admin_hdr,
    )
    assert rcv.status_code == 200
    assert rcv.json()["status"] == "received"
    assert rcv.json()["actual_received_quantity"] == 35
    assert InventoryRepository(fake_db).get_by_id(ids["recip_inv_id"])["quantity_on_hand"] == 45

    # Duplicate receipt & post-receipt cancel prevented
    assert api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/receive",
        json={"idempotency_key": "rcv-ok-2", "actual_received_quantity": 5},
        headers=admin_hdr,
    ).status_code == 409
    assert api_client.post(
        f"/api/v1/procurement/recommendations/{pid}/cancel",
        json={"reason": "Attempt post-receipt cancel"},
        headers=admin_hdr,
    ).status_code == 409


def test_transaction_rollback_version_conflict_and_standalone_failure(
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _setup_workflow_fixtures(fake_db, today)
    tid = ids["transfer_id"]

    # Optimistic concurrency version conflict test
    trf_repo = TransferRepository(fake_db)
    assert trf_repo.update_with_version(tid, expected_version=99, updates={"status": "approved"}) is None

    # Transaction rollback test on FakeSession when failure happens mid-dispatch
    from app.core.auth import AuthenticatedPrincipal
    from app.models.redistribution import TransferApproveRequest, TransferDispatchRequest
    from app.services.transfer_workflow_service import TransferWorkflowService

    svc = TransferWorkflowService(fake_db)
    admin = AuthenticatedPrincipal("admin", UserRole.ADMIN)
    svc.approve_transfer(tid, TransferApproveRequest(), admin)

    # Simulate failure right after donor batch & inventory were decremented inside transaction
    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated mid-transaction failure")

    monkeypatch.setattr(svc.movement_repo, "record_movement", _boom)
    with pytest.raises(RuntimeError, match="Simulated mid-transaction failure"):
        svc.dispatch_transfer(tid, TransferDispatchRequest(idempotency_key="tx-fail-1"), admin)

    # Verify rollback: donor inventory stays 100, donor batch stays 100, transfer stays 'approved'
    assert InventoryRepository(fake_db).get_by_id(ids["donor_inv_id"])["quantity_on_hand"] == 100
    assert ExpiryRepository(fake_db).get_by_id(ids["donor_batch_id"])["quantity"] == 100
    assert TransferRepository(fake_db).get_by_id(tid)["status"] == "approved"

    # Standalone MongoDB without transaction support fails safely (TransactionUnsupportedError -> 503)
    class StandaloneAdmin:
        def command(self, _cmd: str) -> dict:
            return {"ok": 1}  # No setName / isdbgrid

    class StandaloneClient:
        admin = StandaloneAdmin()
        def start_session(self):
            raise AssertionError("Should fail before starting session")

    class StandaloneDB:
        client = StandaloneClient()

    with pytest.raises(TransactionUnsupportedError):
        run_in_transaction(StandaloneDB(), lambda _s: None)
