"""Tests for InventoryService rules, validation errors, and expiry date constraints."""

from datetime import date, timedelta
from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.models.expiry import ExpiryBatchCreate
from app.models.inventory import InventoryCreate
from app.services.inventory_service import InventoryService
from app.services.seed_service import SeedService
from tests.conftest import FakeDatabase


def test_negative_inventory_prevented_in_schema_and_service(fake_db: FakeDatabase) -> None:
    with pytest.raises(ValidationError):
        InventoryCreate(
            facility_id="fac1",
            medicine_id="med1",
            quantity_on_hand=-5,
            quantity_reserved=0,
            safety_stock=10,
            reorder_point=15,
            max_capacity=100,
            lead_time_days=4,
        )

    with pytest.raises(ValidationError):
        InventoryCreate(
            facility_id="fac1",
            medicine_id="med1",
            quantity_on_hand=10,
            quantity_reserved=15,
            safety_stock=5,
            reorder_point=8,
            max_capacity=100,
            lead_time_days=4,
        )

    SeedService(fake_db).seed_all()
    fac_a = fake_db.facilities.find_one({"code": "FAC-001"})
    med_x = fake_db.medicines.find_one({"sku": "MED-001"})
    service = InventoryService(fake_db)

    with pytest.raises(ValidationDomainError):
        service.adjust_stock(
            facility_id=str(fac_a["_id"]),
            medicine_id=str(med_x["_id"]),
            quantity_delta=-10,  # Current is 5 -> would become -5
            reason="test_negative",
        )

    with pytest.raises(ValidationDomainError):
        service.validate_stock_availability(
            facility_id=str(fac_a["_id"]),
            medicine_id=str(med_x["_id"]),
            requested_quantity=10,  # Only 5 available
        )


def test_invalid_facility_and_medicine_references_raise_not_found(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "inv-validation-secret"
    monkeypatch.setenv("AUTH_SECRET_KEY", secret)
    get_settings.cache_clear()
    headers = {"Authorization": f"Bearer {create_signed_token('test-admin', UserRole.ADMIN, secret_key=secret)}"}
    SeedService(fake_db).seed_all()
    service = InventoryService(fake_db)

    fac_a = fake_db.facilities.find_one({"code": "FAC-001"})
    med_x = fake_db.medicines.find_one({"sku": "MED-001"})

    with pytest.raises(NotFoundError):
        service.get_inventory_by_facility("nonexistent-facility-id")

    with pytest.raises(NotFoundError):
        service.get_inventory_by_medicine("nonexistent-medicine-id")

    with pytest.raises(NotFoundError):
        service.adjust_stock(
            facility_id="nonexistent-facility-id",
            medicine_id=str(med_x["_id"]),
            quantity_delta=1,
        )

    with pytest.raises(NotFoundError):
        service.adjust_stock(
            facility_id=str(fac_a["_id"]),
            medicine_id="nonexistent-medicine-id",
            quantity_delta=1,
        )

    resp_bad_fac = api_client.get("/api/v1/inventory/nonexistent-facility-id", headers=headers)
    assert resp_bad_fac.status_code == 404
    assert resp_bad_fac.json()["error"]["code"] == "NOT_FOUND"

    resp_bad_med = api_client.get("/api/v1/inventory?medicine_id=nonexistent-medicine-id", headers=headers)
    assert resp_bad_med.status_code == 404
    assert resp_bad_med.json()["error"]["code"] == "NOT_FOUND"


def test_expiry_date_validation_rejects_invalid_dates() -> None:
    today = date.today()

    # expiry_date <= manufacture_date
    with pytest.raises(ValidationError):
        ExpiryBatchCreate(
            batch_number="BATCH-ERR-01",
            facility_id="fac1",
            medicine_id="med1",
            inventory_id="inv1",
            quantity=10,
            manufacture_date=today,
            expiry_date=today - timedelta(days=1),
            unit_cost=10.0,
        )

    # reserved_quantity > quantity
    with pytest.raises(ValidationError):
        ExpiryBatchCreate(
            batch_number="BATCH-ERR-02",
            facility_id="fac1",
            medicine_id="med1",
            inventory_id="inv1",
            quantity=10,
            reserved_quantity=12,
            manufacture_date=today - timedelta(days=30),
            expiry_date=today + timedelta(days=60),
            unit_cost=10.0,
        )

    # Past expiry date rejected when receiving new batch
    with pytest.raises(ValidationError):
        ExpiryBatchCreate(
            batch_number="BATCH-ERR-03",
            facility_id="fac1",
            medicine_id="med1",
            inventory_id="inv1",
            quantity=10,
            manufacture_date=today - timedelta(days=60),
            expiry_date=today - timedelta(days=1),
            unit_cost=10.0,
            validate_not_expired=True,
        )
