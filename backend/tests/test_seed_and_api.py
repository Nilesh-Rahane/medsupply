"""Tests for idempotent synthetic seeding and Phase 1 read endpoints."""

from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from tests.conftest import FakeDatabase

TEST_AUTH_SECRET = "phase5c21a-test-secret-key"


def _admin_headers(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    monkeypatch.setenv("AUTH_SECRET_KEY", TEST_AUTH_SECRET)
    get_settings.cache_clear()
    token = create_signed_token("test-admin", UserRole.ADMIN, secret_key=TEST_AUTH_SECRET)
    return {"Authorization": f"Bearer {token}"}


def test_seed_creates_consistent_simulated_dataset_and_scenarios(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = api_client.post("/api/v1/admin/seed", headers=_admin_headers(monkeypatch))
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "seeded"
    assert data["data_label"] == "SIMULATED"
    assert data["facilities_count"] == 9
    assert data["medicines_count"] == 15
    assert data["inventory_count"] == 45
    assert data["batches_count"] > 45
    assert data["consumption_records_count"] == 45 * 120
    assert data["procurement_orders_count"] == 4

    # Verify Scenario A (FAC-001 + MED-001 = 5 units), Scenario B (FAC-002 + MED-001 = 100 units), Scenario C (FAC-003 + MED-003 = 240 units)
    fac_a = fake_db.facilities.find_one({"code": "FAC-001"})
    fac_b = fake_db.facilities.find_one({"code": "FAC-002"})
    fac_c = fake_db.facilities.find_one({"code": "FAC-003"})
    med_x = fake_db.medicines.find_one({"sku": "MED-001"})
    med_z = fake_db.medicines.find_one({"sku": "MED-003"})

    assert fac_a and fac_b and fac_c and med_x and med_z
    assert fac_a["data_label"] == "SIMULATED"

    inv_a = fake_db.inventory.find_one({"facility_id": str(fac_a["_id"]), "medicine_id": str(med_x["_id"])})
    inv_b = fake_db.inventory.find_one({"facility_id": str(fac_b["_id"]), "medicine_id": str(med_x["_id"])})
    inv_c = fake_db.inventory.find_one({"facility_id": str(fac_c["_id"]), "medicine_id": str(med_z["_id"])})

    assert inv_a["quantity_on_hand"] == 5
    assert inv_b["quantity_on_hand"] == 100
    assert inv_b["quantity_on_hand"] > inv_b["safety_stock"]
    assert inv_c["quantity_on_hand"] == 240
    assert inv_c["quantity_on_hand"] > inv_c["safety_stock"]

    # Audit log written
    assert fake_db.audit_logs.count_documents({"action": "SEED_EXECUTED"}) == 1


def test_seed_is_idempotent_and_prevents_duplicates(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = _admin_headers(monkeypatch)
    first = api_client.post("/api/v1/admin/seed", headers=headers)
    assert first.status_code == 200

    second = api_client.post("/api/v1/admin/seed", headers=headers)
    assert second.status_code == 200

    assert fake_db.facilities.count_documents() == 9
    assert fake_db.medicines.count_documents() == 15
    assert fake_db.inventory.count_documents() == 45
    assert fake_db.consumption_history.count_documents() == 45 * 120
    assert fake_db.procurement_orders.count_documents() == 4


def test_facilities_medicines_and_inventory_endpoints(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = _admin_headers(monkeypatch)
    seed_resp = api_client.post("/api/v1/admin/seed", headers=headers)
    assert seed_resp.status_code == 200

    fac_resp = api_client.get("/api/v1/facilities?page=1&page_size=5", headers=headers)
    assert fac_resp.status_code == 200
    fac_body = fac_resp.json()
    assert fac_body["total"] == 9
    assert len(fac_body["items"]) == 5

    med_resp = api_client.get("/api/v1/medicines?is_critical=true&page=1&page_size=20", headers=headers)
    assert med_resp.status_code == 200
    med_body = med_resp.json()
    assert med_body["total"] > 0
    assert all(m["is_critical"] is True for m in med_body["items"])

    inv_resp = api_client.get("/api/v1/inventory?page=1&page_size=10", headers=headers)
    assert inv_resp.status_code == 200
    inv_body = inv_resp.json()
    assert inv_body["total"] == 45
    assert len(inv_body["items"]) == 10
    first_item = inv_body["items"][0]
    assert first_item["avg_daily_consumption"] > 0
    assert first_item["days_of_inventory_remaining"] is not None

    facility_id = fac_body["items"][0]["id"]
    fac_inv_resp = api_client.get(f"/api/v1/inventory/{facility_id}", headers=headers)
    assert fac_inv_resp.status_code == 200
    fac_inv = fac_inv_resp.json()
    assert fac_inv["facility_id"] == facility_id
    assert fac_inv["total_skus"] == 5
    assert fac_inv["critical_items_count"] >= 1
