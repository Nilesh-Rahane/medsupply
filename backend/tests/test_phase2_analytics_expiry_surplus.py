"""Comprehensive Phase 2 tests for Inventory Analytics, Expiry Intelligence, and Surplus Detection."""

from datetime import date, datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings

from app.core.exceptions import NotFoundError, ValidationDomainError
from app.models.common import BatchStatus, FacilityType, MedicineCategory, RiskLevel
from app.models.consumption import ConsumptionHistoryCreate
from app.models.expiry import ExpiryBatchCreate, ExpiryStatus
from app.models.facility import FacilityCreate
from app.models.inventory import InventoryCreate
from app.models.medicine import MedicineCreate
from app.repositories.consumption_repository import ConsumptionRepository
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.services.analytics_service import InventoryAnalyticsService
from app.services.expiry_service import ExpiryIntelligenceService
from app.services.inventory_service import InventoryService, StockRiskThresholds
from app.services.seed_service import SeedService
from app.services.surplus_service import SurplusDetectionService
from tests.conftest import FakeDatabase


def _setup_deterministic_fixture(db: FakeDatabase, ref_date: date) -> dict[str, str]:
    """Create a deterministic multi-facility dataset for exact formula assertions."""
    fac_repo = FacilityRepository(db)
    med_repo = MedicineRepository(db)
    inv_repo = InventoryRepository(db)
    exp_repo = ExpiryRepository(db)
    con_repo = ConsumptionRepository(db)

    fac_1 = fac_repo.upsert_facility(
        FacilityCreate(
            code="TEST-FAC-1",
            name="Alpha Hospital",
            type=FacilityType.HOSPITAL,
            region="Central",
            coordinates={"lat": 40.7, "lng": -74.0},
            storage_capacity_units=5000,
        ).model_dump()
    )
    fac_2 = fac_repo.upsert_facility(
        FacilityCreate(
            code="TEST-FAC-2",
            name="Beta Depot",
            type=FacilityType.WAREHOUSE,
            region="North",
            coordinates={"lat": 40.8, "lng": -73.9},
            storage_capacity_units=15000,
        ).model_dump()
    )

    med_1 = med_repo.upsert_medicine(
        MedicineCreate(
            sku="TEST-MED-1",
            name="Insulin Test",
            generic_name="Insulin",
            category=MedicineCategory.ENDOCRINE,
            unit="vials",
            is_critical=True,
            requires_cold_chain=True,
            unit_cost=20.0,
            default_lead_time_days=4,
            shelf_life_days=365,
        ).model_dump()
    )
    med_2 = med_repo.upsert_medicine(
        MedicineCreate(
            sku="TEST-MED-2",
            name="Saline Test",
            generic_name="NaCl",
            category=MedicineCategory.IV_FLUID,
            unit="bags",
            is_critical=False,
            requires_cold_chain=False,
            unit_cost=5.0,
            default_lead_time_days=3,
            shelf_life_days=730,
        ).model_dump()
    )

    # FAC-1 + MED-1: On-hand=20, Reserved=10 => Available=10, avg_burn=5.0/day => 2.0 days (CRITICAL < 3d)
    inv_1 = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=fac_1["id"],
            medicine_id=med_1["id"],
            quantity_on_hand=20,
            quantity_reserved=10,
            safety_stock=15,
            reorder_point=25,
            max_capacity=200,
            lead_time_days=4,
        ).model_dump()
    )
    # Two batches: 5 expired (-3 days) + 15 critical (+5 days, 10 reserved)
    exp_repo.upsert_batch(
        ExpiryBatchCreate(
            batch_number="B-EXP-NEG",
            facility_id=fac_1["id"],
            medicine_id=med_1["id"],
            inventory_id=inv_1["id"],
            quantity=5,
            reserved_quantity=0,
            manufacture_date=ref_date - timedelta(days=368),
            expiry_date=ref_date - timedelta(days=3),
            unit_cost=20.0,
            status=BatchStatus.EXPIRED,
        ).model_dump()
    )
    exp_repo.upsert_batch(
        ExpiryBatchCreate(
            batch_number="B-CRIT-5D",
            facility_id=fac_1["id"],
            medicine_id=med_1["id"],
            inventory_id=inv_1["id"],
            quantity=15,
            reserved_quantity=10,
            manufacture_date=ref_date - timedelta(days=360),
            expiry_date=ref_date + timedelta(days=5),
            unit_cost=20.0,
            status=BatchStatus.NEAR_EXPIRY,
        ).model_dump()
    )

    # FAC-2 + MED-1: On-hand=160, Reserved=10 => Available=150; batches: 20 expired + 30 warning (20d) + 50 upcoming (75d) + 60 healthy (150d, 10 reserved)
    # Usable non-expired available = 30 + 50 + (60-10) = 130. avg_burn=2.0/day.
    # 14-day planning stock = safety(30) + 14*2.0(28) = 58. Potential surplus = 130 - 58 = 72.
    inv_2 = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=fac_2["id"],
            medicine_id=med_1["id"],
            quantity_on_hand=160,
            quantity_reserved=10,
            safety_stock=30,
            reorder_point=45,
            max_capacity=500,
            lead_time_days=4,
        ).model_dump()
    )
    for b_num, qty, res, exp_off, b_stat in [
        ("B-EXP-2", 20, 0, -5, BatchStatus.EXPIRED),
        ("B-WARN-20D", 30, 0, 20, BatchStatus.NEAR_EXPIRY),
        ("B-UP-75D", 50, 0, 75, BatchStatus.ACTIVE),
        ("B-HLTH-150D", 60, 10, 150, BatchStatus.ACTIVE),
    ]:
        exp_repo.upsert_batch(
            ExpiryBatchCreate(
                batch_number=b_num,
                facility_id=fac_2["id"],
                medicine_id=med_1["id"],
                inventory_id=inv_2["id"],
                quantity=qty,
                reserved_quantity=res,
                manufacture_date=ref_date - timedelta(days=100),
                expiry_date=ref_date + timedelta(days=exp_off),
                unit_cost=20.0,
                status=b_stat,
            ).model_dump()
        )

    # FAC-2 + MED-2: Zero consumption handling (no consumption records), Available=50, safety=20 -> HEALTHY, days=None
    inv_3 = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=fac_2["id"],
            medicine_id=med_2["id"],
            quantity_on_hand=50,
            quantity_reserved=0,
            safety_stock=20,
            reorder_point=30,
            max_capacity=300,
            lead_time_days=3,
        ).model_dump()
    )
    exp_repo.upsert_batch(
        ExpiryBatchCreate(
            batch_number="B-SAL-120D",
            facility_id=fac_2["id"],
            medicine_id=med_2["id"],
            inventory_id=inv_3["id"],
            quantity=50,
            reserved_quantity=0,
            manufacture_date=ref_date - timedelta(days=60),
            expiry_date=ref_date + timedelta(days=120),
            unit_cost=5.0,
            status=BatchStatus.ACTIVE,
        ).model_dump()
    )

    # Consumption history over past 10 days (ending today)
    records = []
    for d in range(10):
        day = ref_date - timedelta(days=d)
        records.append(
            ConsumptionHistoryCreate(
                facility_id=fac_1["id"],
                medicine_id=med_1["id"],
                date=day,
                units_consumed=5.0,
                day_of_week=day.weekday(),
            ).model_dump()
        )
        records.append(
            ConsumptionHistoryCreate(
                facility_id=fac_2["id"],
                medicine_id=med_1["id"],
                date=day,
                units_consumed=2.0,
                day_of_week=day.weekday(),
            ).model_dump()
        )
    con_repo.bulk_upsert_records(records)

    return {
        "fac_1": fac_1["id"],
        "fac_2": fac_2["id"],
        "med_1": med_1["id"],
        "med_2": med_2["id"],
    }


def test_available_stock_and_reserved_exclusion_and_no_negative() -> None:
    assert InventoryService.calculate_available_stock(100, 25) == 75
    assert InventoryService.calculate_available_stock(10, 10) == 0

    with pytest.raises(ValidationDomainError):
        InventoryService.calculate_available_stock(10, 15)
    with pytest.raises(ValidationDomainError):
        InventoryService.calculate_available_stock(-1, 0)
    with pytest.raises(ValidationDomainError):
        InventoryService.estimate_days_of_inventory_remaining(-5, 2.0)


def test_zero_consumption_and_configurable_stock_classification(fake_db: FakeDatabase) -> None:
    svc = InventoryService(fake_db, thresholds=StockRiskThresholds(critical_days=3.0, high_days=7.0, watch_days=14.0))

    # Zero consumption -> None (never Inf or NaN)
    assert svc.estimate_days_of_inventory_remaining(50, 0.0) is None
    assert svc.classify_stock_status(available_stock=50, safety_stock=20, days_remaining=None) == RiskLevel.HEALTHY
    assert svc.classify_stock_status(available_stock=15, safety_stock=20, days_remaining=None) == RiskLevel.HIGH
    assert svc.classify_stock_status(available_stock=0, safety_stock=20, days_remaining=None) == RiskLevel.CRITICAL

    # Configurable thresholds
    assert svc.classify_stock_status(10, 5, 2.5) == RiskLevel.CRITICAL
    assert svc.classify_stock_status(20, 5, 5.0) == RiskLevel.HIGH
    assert svc.classify_stock_status(40, 5, 10.0) == RiskLevel.WATCH
    assert svc.classify_stock_status(100, 5, 20.0) == RiskLevel.HEALTHY

    # Custom threshold override
    custom = StockRiskThresholds(critical_days=6.0, high_days=10.0, watch_days=20.0)
    assert svc.classify_stock_status(20, 5, 5.0, thresholds=custom) == RiskLevel.CRITICAL


def test_expiry_windows_fefo_and_expired_exclusion(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    _setup_deterministic_fixture(fake_db, today)
    expiry_svc = ExpiryIntelligenceService(fake_db, reference_date=today)

    overview = expiry_svc.get_expiry_overview()
    assert overview.expired_batches_count == 2
    assert overview.expired_units == 25  # 5 + 20
    assert overview.expiring_within_7_days.available_units == 5  # 15 - 10 reserved
    assert overview.expiring_within_30_days.available_units == 35  # 5 + 30
    assert overview.expiring_within_90_days.available_units == 85  # 5 + 30 + 50
    assert overview.status_distribution[ExpiryStatus.EXPIRED.value] == 2
    assert overview.status_distribution[ExpiryStatus.CRITICAL.value] == 1
    assert overview.status_distribution[ExpiryStatus.WARNING.value] == 1
    assert overview.status_distribution[ExpiryStatus.UPCOMING.value] == 1
    assert overview.status_distribution[ExpiryStatus.HEALTHY.value] == 2

    batches_page = expiry_svc.list_batches(page=1, page_size=20)
    dates = [b.expiry_date for b in batches_page.items]
    assert dates == sorted(dates)  # Strict FEFO ascending order

    # Expired batches must never be marked transferable
    expired_items = [b for b in batches_page.items if b.expiry_status == ExpiryStatus.EXPIRED]
    assert len(expired_items) == 2
    assert all(b.is_transferable is False for b in expired_items)
    assert all("DO_NOT_TRANSFER" in b.recommended_action for b in expired_items)

    critical_page = expiry_svc.get_critical_batches()
    assert critical_page.total == 3  # 2 expired + 1 critical (5 days)


def test_surplus_calculation_safety_stock_and_expired_exclusion(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _setup_deterministic_fixture(fake_db, today)
    surplus_svc = SurplusDetectionService(fake_db, reference_date=today)

    all_eval = surplus_svc.list_facility_surplus(only_surplus=False, planning_horizon_days=14)
    by_pair = {(item.facility_id, item.medicine_id): item for item in all_eval.items}

    # FAC-1 + MED-1: Available 10 (5 expired excluded -> usable 5), safety 15 -> NO surplus
    s1 = by_pair[(ids["fac_1"], ids["med_1"])]
    assert s1.has_surplus is False
    assert s1.transferable_surplus_units == 0
    assert s1.expired_stock_excluded == 5

    # FAC-2 + MED-1: On-hand 160, reserved 10, expired 20 -> usable 130; required = 30 + (2.0*14)=58 -> surplus 72
    s2 = by_pair[(ids["fac_2"], ids["med_1"])]
    assert s2.has_surplus is True
    assert s2.reserved_stock == 10
    assert s2.expired_stock_excluded == 20
    assert s2.usable_non_expired_stock == 130
    assert s2.potential_surplus_units == 72
    assert s2.transferable_surplus_units == 72
    assert s2.usable_non_expired_stock - s2.transferable_surplus_units >= s2.safety_stock
    assert s2.is_authorization is False
    assert s2.indicator_type == "planning_indicator"

    # Safety stock protection when avg_burn is 0: usable 50, safety 20 -> transferable <= 30 (50-20)
    s3 = by_pair[(ids["fac_2"], ids["med_2"])]
    assert s3.transferable_surplus_units == 30
    assert s3.usable_non_expired_stock - s3.transferable_surplus_units == s3.safety_stock


def test_analytics_endpoints_facility_medicine_pagination_and_dates(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "phase2-analytics-secret"
    monkeypatch.setenv("AUTH_SECRET_KEY", secret)
    get_settings.cache_clear()
    headers = {"Authorization": f"Bearer {create_signed_token('test-admin', UserRole.ADMIN, secret_key=secret)}"}

    today = datetime.now(timezone.utc).date()
    ids = _setup_deterministic_fixture(fake_db, today)

    # Analytics overview
    ov = api_client.get("/api/v1/analytics/overview", headers=headers)
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["total_facilities"] == 2
    assert ov_data["total_medicines_tracked"] == 2
    assert ov_data["total_inventory_records"] == 3
    assert ov_data["total_inventory_units"] == 230
    assert ov_data["total_reserved_units"] == 20
    assert ov_data["total_available_units"] == 210
    assert ov_data["indicator_type"] == "calculated_risk_indicator"

    # Paginated inventory analytics
    inv_p1 = api_client.get("/api/v1/analytics/inventory?page=1&page_size=2", headers=headers)
    assert inv_p1.status_code == 200
    assert inv_p1.json()["total"] == 3
    assert len(inv_p1.json()["items"]) == 2
    assert inv_p1.json()["total_pages"] == 2

    # Facility-wise analytics
    fac_resp = api_client.get(f"/api/v1/analytics/inventory/{ids['fac_1']}", headers=headers)
    assert fac_resp.status_code == 200
    assert fac_resp.json()["summary"]["critical_count"] == 1

    # Medicine-wise analytics
    med_resp = api_client.get(f"/api/v1/analytics/medicine/{ids['med_1']}", headers=headers)
    assert med_resp.status_code == 200
    assert med_resp.json()["summary"]["facilities_count"] == 2
    assert med_resp.json()["summary"]["total_available"] == 160  # 10 + 150

    # Consumption analytics with date range filter
    start_str = (today - timedelta(days=4)).isoformat()
    end_str = today.isoformat()
    con_resp = api_client.get(f"/api/v1/analytics/consumption?start_date={start_str}&end_date={end_str}", headers=headers)
    assert con_resp.status_code == 200
    con_data = con_resp.json()
    assert len(con_data["trends"]) == 5
    # 5 days * (5.0 + 2.0) = 35.0
    assert con_data["total_units_consumed"] == 35.0
    assert len(con_data["top_medicines"]) == 1

    # Expiry & Surplus endpoints
    assert api_client.get("/api/v1/expiry/overview", headers=headers).status_code == 200
    assert api_client.get("/api/v1/expiry/batches?page=1&page_size=3", headers=headers).json()["total"] == 7
    assert api_client.get("/api/v1/expiry/critical", headers=headers).json()["total"] == 3
    assert api_client.get("/api/v1/surplus/overview", headers=headers).json()["surplus_records_count"] == 2
    assert api_client.get("/api/v1/surplus/facilities?only_surplus=true", headers=headers).json()["total"] == 2


def test_invalid_ids_bad_date_ranges_and_empty_inventory(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "phase2-invalid-secret"
    monkeypatch.setenv("AUTH_SECRET_KEY", secret)
    get_settings.cache_clear()
    headers = {"Authorization": f"Bearer {create_signed_token('test-admin', UserRole.ADMIN, secret_key=secret)}"}

    # Empty inventory scenarios should succeed cleanly with zero counts
    assert api_client.get("/api/v1/analytics/overview", headers=headers).json()["total_inventory_records"] == 0
    assert api_client.get("/api/v1/analytics/consumption", headers=headers).json()["total_units_consumed"] == 0.0
    assert api_client.get("/api/v1/expiry/overview", headers=headers).json()["total_batches_analyzed"] == 0
    assert api_client.get("/api/v1/surplus/overview", headers=headers).json()["surplus_records_count"] == 0

    # Invalid facility & medicine IDs -> 404
    assert api_client.get("/api/v1/analytics/inventory/bad-fac-id", headers=headers).status_code == 404
    assert api_client.get("/api/v1/analytics/medicine/bad-med-id", headers=headers).status_code == 404
    assert api_client.get("/api/v1/expiry/batches?facility_id=bad-fac-id", headers=headers).status_code == 404
    assert api_client.get("/api/v1/surplus/facilities?medicine_id=bad-med-id", headers=headers).status_code == 404

    with pytest.raises(NotFoundError):
        InventoryAnalyticsService(fake_db).get_facility_analytics("missing")
    with pytest.raises(NotFoundError):
        InventoryAnalyticsService(fake_db).get_medicine_analytics("missing")

    # Invalid date range (start_date > end_date) -> 422
    bad_dates = api_client.get("/api/v1/analytics/consumption?start_date=2026-12-10&end_date=2026-12-01", headers=headers)
    assert bad_dates.status_code == 422
    assert bad_dates.json()["error"]["code"] == "DOMAIN_VALIDATION_ERROR"


def test_phase2_analytics_with_seeded_simulation_data(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "phase2-seed-test-secret"
    monkeypatch.setenv("AUTH_SECRET_KEY", secret)
    get_settings.cache_clear()
    token = create_signed_token("test-admin", UserRole.ADMIN, secret_key=secret)
    headers = {"Authorization": f"Bearer {token}"}
    assert (
        api_client.post(
            "/api/v1/admin/seed",
            headers=headers,
        ).status_code
        == 200
    )

    ov = api_client.get("/api/v1/analytics/overview", headers=headers).json()
    assert ov["total_facilities"] == 9
    assert ov["total_medicines_tracked"] == 15
    assert ov["total_inventory_records"] == 45
    assert ov["medicines_with_critical_stock"] >= 1

    exp_ov = api_client.get("/api/v1/expiry/overview", headers=headers).json()
    assert exp_ov["total_batches_analyzed"] >= 45
    assert exp_ov["expiring_within_30_days"]["batch_count"] >= 4

    surplus_ov = api_client.get("/api/v1/surplus/overview", headers=headers).json()
    assert surplus_ov["surplus_records_count"] >= 2
