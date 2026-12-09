"""Phase 5C.2.1-A tests: Admin Seed RBAC, Seeder Overwrite Protection, Dry-Run, and UTC Date Consistency."""

from datetime import date, datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from app.services.seed_service import SeedService
from tests.conftest import FakeDatabase

TEST_AUTH_SECRET = "phase5c21a-hardening-secret"


def _auth_headers(
    monkeypatch: pytest.MonkeyPatch,
    role: UserRole,
    actor_id: str = "test-user",
    facility_ids: list[str] | None = None,
) -> dict[str, str]:
    monkeypatch.setenv("AUTH_SECRET_KEY", TEST_AUTH_SECRET)
    get_settings.cache_clear()
    token = create_signed_token(
        actor_id,
        role,
        facility_ids or [],
        secret_key=TEST_AUTH_SECRET,
    )
    return {"Authorization": f"Bearer {token}"}


def test_admin_seed_requires_admin_role(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unauthenticated -> 401
    unauth = api_client.post("/api/v1/admin/seed")
    assert unauth.status_code == 401

    # Non-admin roles -> 403 (even if overwrite_existing=True is requested)
    for role in (UserRole.VIEWER, UserRole.FACILITY_MANAGER, UserRole.INVENTORY_OPERATOR):
        headers = _auth_headers(monkeypatch, role, actor_id=f"user-{role.value}", facility_ids=["fac-1"])
        resp = api_client.post(
            "/api/v1/admin/seed",
            json={"dry_run": False, "overwrite_existing": True},
            headers=headers,
        )
        assert resp.status_code == 403

    assert fake_db.facilities.count_documents() == 0

    # ADMIN -> 200 authorized execution on FakeDatabase
    admin_headers = _auth_headers(monkeypatch, UserRole.ADMIN, actor_id="ops-admin")
    ok = api_client.post("/api/v1/admin/seed", headers=admin_headers)
    assert ok.status_code == 200
    body = ok.json()
    assert body["status"] == "seeded"
    assert body["data_label"] == "SIMULATED"
    assert fake_db.facilities.count_documents() == 9


def test_seed_dry_run_empty_db_writes_nothing(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin_headers = _auth_headers(monkeypatch, UserRole.ADMIN, actor_id="ops-admin")
    resp = api_client.post(
        "/api/v1/admin/seed",
        json={"dry_run": True, "overwrite_existing": False},
        headers=admin_headers,
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["status"] == "dry_run"
    assert data["dry_run"] is True
    assert data["data_label"] == "SIMULATED"
    assert data["planned_inserts"]["facilities"] == 9
    assert data["planned_inserts"]["medicines"] == 15
    assert data["planned_inserts"]["inventory"] == 45
    assert data["planned_inserts"]["expiry_batches"] == data["batches_count"]
    assert data["planned_inserts"]["consumption_history"] == 45 * 120
    assert data["planned_inserts"]["procurement_orders"] == 4
    assert all(v == 0 for v in data["existing_records"].values())
    assert data["conflicts"] == []

    # Zero writes to any collection including audit_logs
    assert fake_db.facilities.count_documents() == 0
    assert fake_db.medicines.count_documents() == 0
    assert fake_db.inventory.count_documents() == 0
    assert fake_db.expiry_batches.count_documents() == 0
    assert fake_db.consumption_history.count_documents() == 0
    assert fake_db.procurement_orders.count_documents() == 0
    assert fake_db.audit_logs.count_documents() == 0


def test_seed_protects_existing_records_and_supports_explicit_overwrite(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin_headers = _auth_headers(monkeypatch, UserRole.ADMIN, actor_id="ops-admin")
    first = api_client.post("/api/v1/admin/seed", headers=admin_headers)
    assert first.status_code == 200

    fac_a = fake_db.facilities.find_one({"code": "FAC-001"})
    med_x = fake_db.medicines.find_one({"sku": "MED-001"})
    assert fac_a and med_x

    # Simulate operator modifications on existing records
    fake_db.inventory.update_many(
        {"facility_id": str(fac_a["_id"]), "medicine_id": str(med_x["_id"])},
        {"$set": {"quantity_on_hand": 999}},
    )
    fake_db.expiry_batches.update_many(
        {"batch_number": "BATCH-FAC-001-MED-001-01"},
        {"$set": {"quantity": 999}},
    )
    fake_db.procurement_orders.update_many(
        {"po_number": "PO-SIM-2026-001"},
        {"$set": {"recommended_qty": 777}},
    )

    # Dry-run detects existing records and conflicts without mutating
    dry = api_client.post(
        "/api/v1/admin/seed",
        json={"dry_run": True},
        headers=admin_headers,
    )
    assert dry.status_code == 200
    dry_data = dry.json()
    assert dry_data["existing_records"]["facilities"] == 9
    assert dry_data["existing_records"]["inventory"] == 45
    assert dry_data["existing_records"]["procurement_orders"] == 4
    assert "inventory:FAC-001:MED-001" in dry_data["conflicts"]
    assert "procurement_orders:PO-SIM-2026-001" in dry_data["conflicts"]

    # Default re-seed preserves manually modified values and creates no duplicates
    safe_reseed = api_client.post("/api/v1/admin/seed", headers=admin_headers)
    assert safe_reseed.status_code == 200
    safe_data = safe_reseed.json()
    assert safe_data["overwrite_existing"] is False
    assert safe_data["skipped_existing"]["inventory"] == 45
    assert safe_data["skipped_existing"]["procurement_orders"] == 4
    assert safe_data["overwritten_records"]["inventory"] == 0

    inv_after_safe = fake_db.inventory.find_one(
        {"facility_id": str(fac_a["_id"]), "medicine_id": str(med_x["_id"])}
    )
    batch_after_safe = fake_db.expiry_batches.find_one({"batch_number": "BATCH-FAC-001-MED-001-01"})
    po_after_safe = fake_db.procurement_orders.find_one({"po_number": "PO-SIM-2026-001"})
    assert inv_after_safe["quantity_on_hand"] == 999
    assert batch_after_safe["quantity"] == 999
    assert po_after_safe["recommended_qty"] == 777

    # No duplicate records created
    assert fake_db.facilities.count_documents() == 9
    assert fake_db.medicines.count_documents() == 15
    assert fake_db.inventory.count_documents() == 45
    assert fake_db.consumption_history.count_documents() == 45 * 120
    assert fake_db.procurement_orders.count_documents() == 4

    # Explicit overwrite_existing=True updates modified records
    overwrite_resp = api_client.post(
        "/api/v1/admin/seed",
        json={"dry_run": False, "overwrite_existing": True},
        headers=admin_headers,
    )
    assert overwrite_resp.status_code == 200
    ow_data = overwrite_resp.json()
    assert ow_data["overwrite_existing"] is True
    assert ow_data["overwritten_records"]["inventory"] == 45
    assert ow_data["overwritten_records"]["procurement_orders"] == 4

    inv_after_ow = fake_db.inventory.find_one(
        {"facility_id": str(fac_a["_id"]), "medicine_id": str(med_x["_id"])}
    )
    batch_after_ow = fake_db.expiry_batches.find_one({"batch_number": "BATCH-FAC-001-MED-001-01"})
    po_after_ow = fake_db.procurement_orders.find_one({"po_number": "PO-SIM-2026-001"})
    assert inv_after_ow["quantity_on_hand"] == 5
    assert inv_after_ow["is_simulated"] is True
    assert inv_after_ow["data_label"] == "SIMULATED"
    assert batch_after_ow["quantity"] == 5
    assert po_after_ow["recommended_qty"] == 80


def test_seed_uses_utc_date_consistently(
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Mock datetime.now(timezone.utc) near UTC midnight
    fixed_utc_now = datetime(2026, 12, 9, 23, 59, 30, tzinfo=timezone.utc)

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[override]
            if tz is None:
                return fixed_utc_now.replace(tzinfo=None)
            return fixed_utc_now.astimezone(tz)

    monkeypatch.setattr("app.services.seed_service.datetime", FixedDateTime)

    service = SeedService(fake_db)
    summary = service.seed_all(actor="utc-test")
    assert summary.status == "seeded"
    assert summary.data_label == "SIMULATED"

    # Procurement PO-SIM-2026-001 has eta_days=3 from UTC date 2026-12-09 -> 2026-12-12
    po = fake_db.procurement_orders.find_one({"po_number": "PO-SIM-2026-001"})
    assert po is not None
    expected_dt = po["expected_delivery_date"]
    expected_date_str = expected_dt.date().isoformat() if isinstance(expected_dt, datetime) else str(expected_dt)[:10]
    assert expected_date_str == (date(2026, 12, 9) + timedelta(days=3)).isoformat()

    # Consumption history spans [today - 120 days, today - 1 day] relative to UTC date 2026-12-09
    fac_a = fake_db.facilities.find_one({"code": "FAC-001"})
    med_x = fake_db.medicines.find_one({"sku": "MED-001"})
    assert fac_a and med_x
    hist_docs = list(
        fake_db.consumption_history.find({"facility_id": str(fac_a["_id"]), "medicine_id": str(med_x["_id"])})
    )
    assert len(hist_docs) == 120
    dates = sorted(
        d["date"].date().isoformat() if isinstance(d["date"], datetime) else str(d["date"])[:10]
        for d in hist_docs
    )
    assert dates[0] == (date(2026, 12, 9) - timedelta(days=120)).isoformat()
    assert dates[-1] == (date(2026, 12, 9) - timedelta(days=1)).isoformat()
