"""Regression tests for Phase 4A Procurement Calculation Audit & Verification."""

from datetime import date, datetime, timedelta, timezone
import pytest

from app.models.common import BatchStatus, FacilityType, MedicineCategory, ProcurementStatus
from app.models.consumption import ConsumptionHistoryCreate
from app.models.expiry import ExpiryBatchCreate
from app.models.facility import FacilityCreate
from app.models.inventory import InventoryCreate
from app.models.medicine import MedicineCreate
from app.models.procurement import ProcurementOrderCreate, ProcurementPlanRequest
from app.repositories.consumption_repository import ConsumptionRepository
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.procurement_repository import ProcurementRepository
from app.services.procurement_service import ProcurementService
from tests.conftest import FakeDatabase


def _seed_single_pair(
    db: FakeDatabase,
    ref_date: date,
    on_hand: int,
    reserved: int,
    safety_stock: int,
    lead_time_days: int,
    daily_burn: float,
    max_capacity: int = 500,
    batches: list[tuple[int, int, int, BatchStatus]] | None = None,
) -> tuple[str, str]:
    fac = FacilityRepository(db).upsert_facility(
        FacilityCreate(
            code="AUD-FAC",
            name="Audit Hospital",
            type=FacilityType.HOSPITAL,
            region="Metro",
            coordinates={"lat": 40.71, "lng": -74.0},
            storage_capacity_units=2000,
            cold_chain_capable=True,
        ).model_dump()
    )
    med = MedicineRepository(db).upsert_medicine(
        MedicineCreate(
            sku="AUD-MED",
            name="Audit Insulin",
            generic_name="Insulin",
            category=MedicineCategory.ENDOCRINE,
            unit="vials",
            is_critical=True,
            requires_cold_chain=True,
            unit_cost=10.0,
            default_lead_time_days=lead_time_days,
            shelf_life_days=365,
        ).model_dump()
    )
    inv = InventoryRepository(db).upsert_inventory(
        InventoryCreate(
            facility_id=fac["id"],
            medicine_id=med["id"],
            quantity_on_hand=on_hand,
            quantity_reserved=reserved,
            safety_stock=safety_stock,
            reorder_point=safety_stock + 10,
            max_capacity=max_capacity,
            lead_time_days=lead_time_days,
        ).model_dump()
    )
    if batches is not None:
        exp_repo = ExpiryRepository(db)
        for idx, (qty, res, exp_days, st) in enumerate(batches, start=1):
            exp_repo.upsert_batch(
                ExpiryBatchCreate(
                    batch_number=f"AUD-B-{idx}",
                    facility_id=fac["id"],
                    medicine_id=med["id"],
                    inventory_id=inv["id"],
                    quantity=qty,
                    reserved_quantity=res,
                    manufacture_date=ref_date - timedelta(days=100),
                    expiry_date=ref_date + timedelta(days=exp_days),
                    unit_cost=10.0,
                    status=st,
                ).model_dump()
            )
    if daily_burn > 0:
        con_records = []
        for d in range(10):
            day = ref_date - timedelta(days=d)
            con_records.append(
                ConsumptionHistoryCreate(
                    facility_id=fac["id"],
                    medicine_id=med["id"],
                    date=day,
                    units_consumed=daily_burn,
                    day_of_week=day.weekday(),
                ).model_dump()
            )
        ConsumptionRepository(db).bulk_upsert_records(con_records)
    return fac["id"], med["id"]


def test_exact_numerical_audit_example_consistency(fake_db: FakeDatabase) -> None:
    """
    Reproduce the exact numerical example:
    - available = 18, safety_stock = 25, lead_time = 5, planning_horizon = 14 (19d coverage)
    - daily_burn = 73 / 19 (~3.8421) -> 19d demand = 73.0, target = 98.0, recommended_qty = 80
    - On delivery (day 5): 18 + 80 - (5 * 3.8421 = 19.21) = 78.79 (~78.8)
    - End of 19-day horizon: 18 + 80 - 73.0 = 25.0 (= safety_stock)
    """
    today = datetime.now(timezone.utc).date()
    daily_rate = round(73.0 / 19.0, 2)  # 3.84 -> 3.84 * 19 = 72.96
    _seed_single_pair(
        fake_db,
        today,
        on_hand=18,
        reserved=0,
        safety_stock=25,
        lead_time_days=5,
        daily_burn=daily_rate,
    )

    plan = ProcurementService(fake_db, reference_date=today).generate_plan(
        ProcurementPlanRequest(planning_horizon_days=14)
    )
    assert len(plan.recommendations) == 1
    rec = plan.recommendations[0]

    assert rec.calculation_breakdown["available_stock"] == 18
    assert rec.calculation_breakdown["safety_stock"] == 25
    assert rec.calculation_breakdown["coverage_window_days"] == 19
    assert rec.calculation_breakdown["expected_demand_over_horizon"] == pytest.approx(72.96, abs=0.05)
    assert rec.calculation_breakdown["target_stock_level"] == pytest.approx(97.96, abs=0.05)
    assert rec.recommended_qty == 80
    assert rec.demand_during_lead_time == pytest.approx(19.2, abs=0.05)
    assert rec.expected_stock_on_delivery == pytest.approx(78.8, abs=0.05)
    # Mathematically consistent end-of-horizon stock = 18 + 80 - 72.96 = 25.04 (~25 safety stock)
    assert rec.expected_stock_after_procurement == pytest.approx(
        18 + rec.recommended_qty - rec.calculation_breakdown["expected_demand_over_horizon"],
        abs=0.01,
    )
    assert rec.expected_stock_after_procurement == pytest.approx(25.04, abs=0.05)
    assert rec.urgency == "IMMEDIATE"


def test_zero_available_stock_and_demand_gt_available(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    _seed_single_pair(
        fake_db,
        today,
        on_hand=0,
        reserved=0,
        safety_stock=20,
        lead_time_days=4,
        daily_burn=5.0,
    )
    plan = ProcurementService(fake_db, reference_date=today).generate_plan(
        ProcurementPlanRequest(planning_horizon_days=14)
    )
    rec = plan.recommendations[0]
    # 18d demand = 90 + safety 20 = 110
    assert rec.recommended_qty == 110
    assert rec.urgency == "IMMEDIATE"
    assert rec.expected_stock_on_delivery == pytest.approx(110 - 20, abs=0.01)
    assert rec.expected_stock_after_procurement == pytest.approx(20.0, abs=0.01)


def test_incoming_purchase_orders_horizon_filtering(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    fac_id, med_id = _seed_single_pair(
        fake_db,
        today,
        on_hand=10,
        reserved=0,
        safety_stock=20,
        lead_time_days=5,
        daily_burn=4.0,
    )
    proc_repo = ProcurementRepository(fake_db)
    # PO arriving within 19-day coverage window -> INCLUDED (30 units)
    proc_repo.upsert_order(
        ProcurementOrderCreate(
            po_number="PO-IN-WINDOW",
            facility_id=fac_id,
            medicine_id=med_id,
            recommended_qty=30,
            approved_qty=30,
            unit_cost=10.0,
            total_cost=300.0,
            lead_time_days=5,
            expected_delivery_date=today + timedelta(days=4),
            status=ProcurementStatus.ORDERED,
        ).model_dump()
    )
    # PO arriving AFTER 19-day coverage window (day 45) -> EXCLUDED from near-term supply
    proc_repo.upsert_order(
        ProcurementOrderCreate(
            po_number="PO-TOO-LATE",
            facility_id=fac_id,
            medicine_id=med_id,
            recommended_qty=500,
            approved_qty=500,
            unit_cost=10.0,
            total_cost=5000.0,
            lead_time_days=5,
            expected_delivery_date=today + timedelta(days=45),
            status=ProcurementStatus.ORDERED,
        ).model_dump()
    )

    plan = ProcurementService(fake_db, reference_date=today).generate_plan(
        ProcurementPlanRequest(planning_horizon_days=14)
    )
    rec = plan.recommendations[0]
    assert rec.calculation_breakdown["incoming_purchase_orders"] == 30
    assert rec.calculation_breakdown["excluded_late_incoming_pos"] == 500
    # Target = 20 + 4.0*19 = 96; net = 10 + 30 = 40; order = 56
    assert rec.recommended_qty == 56


def test_zero_demand_scenarios(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    # Above safety stock with zero demand -> NO order needed
    _seed_single_pair(
        fake_db,
        today,
        on_hand=30,
        reserved=0,
        safety_stock=20,
        lead_time_days=4,
        daily_burn=0.0,
    )
    plan_ok = ProcurementService(fake_db, reference_date=today).generate_plan()
    assert plan_ok.recommendations_count == 0

    # Below safety stock with zero demand -> order exact safety deficit
    db2 = FakeDatabase()
    _seed_single_pair(
        db2,
        today,
        on_hand=8,
        reserved=0,
        safety_stock=20,
        lead_time_days=4,
        daily_burn=0.0,
    )
    plan_low = ProcurementService(db2, reference_date=today).generate_plan()
    assert plan_low.recommendations_count == 1
    assert plan_low.recommendations[0].recommended_qty == 12
    assert plan_low.recommendations[0].urgency == "IMMEDIATE"


def test_lead_time_changes_and_urgency_classification(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    # available=35, safety=10, burn=5.0 => days_remaining = 7.0
    # With lead_time=5: 5 <= 7.0 < 5+3 (8) => URGENT
    _seed_single_pair(
        fake_db,
        today,
        on_hand=35,
        reserved=0,
        safety_stock=10,
        lead_time_days=5,
        daily_burn=5.0,
    )
    p_short = ProcurementService(fake_db, reference_date=today).generate_plan(
        ProcurementPlanRequest(planning_horizon_days=14)
    ).recommendations[0]
    assert p_short.urgency == "URGENT"
    assert p_short.recommended_qty == (10 + 5 * 19 - 35)  # 70

    # With lead_time=10: 7.0 < 10 => IMMEDIATE and larger order (10 + 5*24 - 35 = 95)
    db2 = FakeDatabase()
    _seed_single_pair(
        db2,
        today,
        on_hand=35,
        reserved=0,
        safety_stock=10,
        lead_time_days=10,
        daily_burn=5.0,
    )
    p_long = ProcurementService(db2, reference_date=today).generate_plan(
        ProcurementPlanRequest(planning_horizon_days=14)
    ).recommendations[0]
    assert p_long.urgency == "IMMEDIATE"
    assert p_long.recommended_qty == 95

    # With lead_time=3: 7.0 >= 3+3 (6) => PLANNED
    db3 = FakeDatabase()
    _seed_single_pair(
        db3,
        today,
        on_hand=35,
        reserved=0,
        safety_stock=10,
        lead_time_days=3,
        daily_burn=5.0,
    )
    p_planned = ProcurementService(db3, reference_date=today).generate_plan(
        ProcurementPlanRequest(planning_horizon_days=14)
    ).recommendations[0]
    assert p_planned.urgency == "PLANNED"


def test_reserved_and_expired_inventory_excluded_and_rounding(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    # On hand = 60, reserved = 10, batches: 25 expired + 35 active (10 reserved) => usable available = 25
    # Safety = 20, lead = 4, horizon = 14 (18d), burn = 3.33 -> 18 * 3.33 = 59.94
    # Target = 20 + 59.94 = 79.94; deficit = 79.94 - 25 = 54.94 -> ceil = 55 integer units
    _seed_single_pair(
        fake_db,
        today,
        on_hand=60,
        reserved=10,
        safety_stock=20,
        lead_time_days=4,
        daily_burn=3.33,
        batches=[
            (25, 0, -4, BatchStatus.EXPIRED),
            (35, 10, 90, BatchStatus.ACTIVE),
        ],
    )
    rec = ProcurementService(fake_db, reference_date=today).generate_plan(
        ProcurementPlanRequest(planning_horizon_days=14)
    ).recommendations[0]

    assert rec.calculation_breakdown["quantity_on_hand"] == 60
    assert rec.calculation_breakdown["reserved_stock_excluded"] == 10
    assert rec.calculation_breakdown["expired_stock_excluded"] == 25
    assert rec.calculation_breakdown["available_stock"] == 25
    assert isinstance(rec.recommended_qty, int)
    assert rec.recommended_qty == 55
    assert rec.expected_stock_after_procurement == pytest.approx(25 + 55 - 59.94, abs=0.05)
