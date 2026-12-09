"""Comprehensive Phase 4A tests for OR-Tools redistribution optimization and procurement planning."""

from datetime import date, datetime, timedelta, timezone
from fastapi.testclient import TestClient
import pytest

from app.core.auth import UserRole, create_signed_token
from app.core.config import get_settings
from app.ml.model_registry import ModelRegistry
from app.models.common import BatchStatus, FacilityType, MedicineCategory, ProcurementStatus, TransferStatus
from app.models.consumption import ConsumptionHistoryCreate
from app.models.expiry import ExpiryBatchCreate
from app.models.facility import FacilityCreate
from app.models.inventory import InventoryCreate
from app.models.medicine import MedicineCreate
from app.models.prediction import PredictionRunRequest
from app.models.procurement import ProcurementOrderCreate, ProcurementPlanRequest
from app.models.redistribution import RedistributionOptimizeRequest
from app.optimization.config import OptimizationConfig
from app.optimization.input_builder import build_medicine_problems
from app.optimization.redistributor import RedistributionOptimizer
from app.repositories.consumption_repository import ConsumptionRepository
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.procurement_repository import ProcurementRepository
from app.repositories.transfer_repository import TransferRepository
from app.services.procurement_service import ProcurementService
from app.services.redistribution_service import RedistributionService
from app.services.seed_service import SeedService
from app.services.stockout_service import StockoutService
from tests.conftest import FakeDatabase


def _build_edge_case_db(db: FakeDatabase, ref_date: date) -> dict[str, str]:
    fac_repo = FacilityRepository(db)
    med_repo = MedicineRepository(db)
    inv_repo = InventoryRepository(db)
    exp_repo = ExpiryRepository(db)
    con_repo = ConsumptionRepository(db)

    donor = fac_repo.upsert_facility(
        FacilityCreate(
            code="OPT-DONOR",
            name="Donor Depot",
            type=FacilityType.WAREHOUSE,
            region="Metro",
            coordinates={"lat": 40.75, "lng": -73.98},
            storage_capacity_units=10000,
            cold_chain_capable=True,
        ).model_dump()
    )
    rec_crit = fac_repo.upsert_facility(
        FacilityCreate(
            code="OPT-REC-CRIT",
            name="Critical Hospital",
            type=FacilityType.HOSPITAL,
            region="Metro",
            coordinates={"lat": 40.71, "lng": -74.00},
            storage_capacity_units=2000,
            cold_chain_capable=True,
        ).model_dump()
    )
    rec_no_cold = fac_repo.upsert_facility(
        FacilityCreate(
            code="OPT-REC-NOCOLD",
            name="Ambient Clinic",
            type=FacilityType.CLINIC,
            region="Metro",
            coordinates={"lat": 40.72, "lng": -73.99},
            storage_capacity_units=1000,
            cold_chain_capable=False,
        ).model_dump()
    )

    med_cold = med_repo.upsert_medicine(
        MedicineCreate(
            sku="OPT-MED-COLD",
            name="Cold Vaccine",
            generic_name="Vaccine",
            category=MedicineCategory.VACCINE,
            unit="doses",
            is_critical=True,
            requires_cold_chain=True,
            unit_cost=25.0,
            default_lead_time_days=5,
            shelf_life_days=365,
        ).model_dump()
    )
    med_ambient = med_repo.upsert_medicine(
        MedicineCreate(
            sku="OPT-MED-AMB",
            name="Amoxicillin Test",
            generic_name="Amoxicillin",
            category=MedicineCategory.ANTIBIOTIC,
            unit="boxes",
            is_critical=True,
            requires_cold_chain=False,
            unit_cost=10.0,
            default_lead_time_days=4,
            shelf_life_days=730,
        ).model_dump()
    )

    # Donor cold medicine: 30 expired + 10 too-short shelf life (5d) + 40 near-expiry rescue (22d) + 80 long (180d, 10 reserved)
    # On-hand = 160, reserved = 10 => available = 150, usable non-expired = 120 (30 expired excluded)
    # avg_burn = 2.0/day => 14d demand = 28, safety = 20 => transferable surplus = 120 - 48 = 72
    inv_d = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=donor["id"],
            medicine_id=med_cold["id"],
            quantity_on_hand=160,
            quantity_reserved=10,
            safety_stock=20,
            reorder_point=35,
            max_capacity=1000,
            lead_time_days=5,
        ).model_dump()
    )
    for b_num, qty, res, exp_off, st in [
        ("B-EXP", 30, 0, -2, BatchStatus.EXPIRED),
        ("B-SHORT-5D", 10, 0, 5, BatchStatus.NEAR_EXPIRY),
        ("B-RESCUE-22D", 40, 0, 22, BatchStatus.NEAR_EXPIRY),
        ("B-LONG-180D", 80, 10, 180, BatchStatus.ACTIVE),
    ]:
        exp_repo.upsert_batch(
            ExpiryBatchCreate(
                batch_number=b_num,
                facility_id=donor["id"],
                medicine_id=med_cold["id"],
                inventory_id=inv_d["id"],
                quantity=qty,
                reserved_quantity=res,
                manufacture_date=ref_date - timedelta(days=100),
                expiry_date=ref_date + timedelta(days=exp_off),
                unit_cost=25.0,
                status=st,
            ).model_dump()
        )

    # Critical recipient (cold-chain capable): 4 units, avg_burn = 4.0/day -> CRITICAL (1.0 day)
    inv_r1 = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=rec_crit["id"],
            medicine_id=med_cold["id"],
            quantity_on_hand=4,
            quantity_reserved=0,
            safety_stock=25,
            reorder_point=40,
            max_capacity=200,
            lead_time_days=5,
        ).model_dump()
    )
    exp_repo.upsert_batch(
        ExpiryBatchCreate(
            batch_number="B-R1",
            facility_id=rec_crit["id"],
            medicine_id=med_cold["id"],
            inventory_id=inv_r1["id"],
            quantity=4,
            manufacture_date=ref_date - timedelta(days=60),
            expiry_date=ref_date + timedelta(days=120),
            unit_cost=25.0,
        ).model_dump()
    )

    # Ambient clinic (NOT cold-chain capable) also low on cold medicine -> MUST BE EXCLUDED by cold-chain constraint!
    inv_r2 = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=rec_no_cold["id"],
            medicine_id=med_cold["id"],
            quantity_on_hand=2,
            quantity_reserved=0,
            safety_stock=15,
            reorder_point=25,
            max_capacity=100,
            lead_time_days=5,
        ).model_dump()
    )
    exp_repo.upsert_batch(
        ExpiryBatchCreate(
            batch_number="B-R2",
            facility_id=rec_no_cold["id"],
            medicine_id=med_cold["id"],
            inventory_id=inv_r2["id"],
            quantity=2,
            manufacture_date=ref_date - timedelta(days=60),
            expiry_date=ref_date + timedelta(days=120),
            unit_cost=25.0,
        ).model_dump()
    )

    # Ambient medicine at Ambient Clinic: low stock (6 units, safety 20, burn 3/day) with NO donor -> unmet demand + procurement
    inv_amb = inv_repo.upsert_inventory(
        InventoryCreate(
            facility_id=rec_no_cold["id"],
            medicine_id=med_ambient["id"],
            quantity_on_hand=6,
            quantity_reserved=0,
            safety_stock=20,
            reorder_point=30,
            max_capacity=150,
            lead_time_days=4,
        ).model_dump()
    )
    exp_repo.upsert_batch(
        ExpiryBatchCreate(
            batch_number="B-AMB-1",
            facility_id=rec_no_cold["id"],
            medicine_id=med_ambient["id"],
            inventory_id=inv_amb["id"],
            quantity=6,
            manufacture_date=ref_date - timedelta(days=60),
            expiry_date=ref_date + timedelta(days=200),
            unit_cost=10.0,
        ).model_dump()
    )

    con_records = []
    for d in range(10):
        day = ref_date - timedelta(days=d)
        for fid, mid, burn in [
            (donor["id"], med_cold["id"], 2.0),
            (rec_crit["id"], med_cold["id"], 4.0),
            (rec_no_cold["id"], med_cold["id"], 3.0),
            (rec_no_cold["id"], med_ambient["id"], 3.0),
        ]:
            con_records.append(
                ConsumptionHistoryCreate(
                    facility_id=fid,
                    medicine_id=mid,
                    date=day,
                    units_consumed=burn,
                    day_of_week=day.weekday(),
                ).model_dump()
            )
    con_repo.bulk_upsert_records(con_records)

    return {
        "donor": donor["id"],
        "rec_crit": rec_crit["id"],
        "rec_no_cold": rec_no_cold["id"],
        "med_cold": med_cold["id"],
        "med_ambient": med_ambient["id"],
    }


def test_optimization_constraints_expiry_cold_chain_safety_and_determinism(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _build_edge_case_db(fake_db, today)
    svc = RedistributionService(fake_db, reference_date=today)

    res1 = svc.optimize_redistribution(RedistributionOptimizeRequest())
    res2 = svc.optimize_redistribution(RedistributionOptimizeRequest())

    # Deterministic quantity & proposal selection across runs
    assert [(r.batch_number, r.target_facility_id, r.quantity) for r in res1.recommendations] == [
        (r.batch_number, r.target_facility_id, r.quantity) for r in res2.recommendations
    ]
    # Re-running on same date must not duplicate persisted proposals
    assert TransferRepository(fake_db).count() == len(res1.recommendations)

    cold_recs = [r for r in res1.recommendations if r.medicine_id == ids["med_cold"]]
    assert len(cold_recs) >= 1

    # Cold-chain constraint: Ambient Clinic (cold_chain_capable=False) must NEVER receive cold vaccine
    assert all(r.target_facility_id == ids["rec_crit"] for r in cold_recs)

    # Expired (B-EXP) and too-short shelf life (B-SHORT-5D < 14d post-transit) must NEVER be selected
    batch_nums = {r.batch_number for r in cold_recs}
    assert "B-EXP" not in batch_nums
    assert "B-SHORT-5D" not in batch_nums

    # FEFO rescue bonus: B-RESCUE-22D (40 units) should be prioritized first
    assert "B-RESCUE-22D" in batch_nums

    # Safety stock & surplus protection: total transferred <= 72 transferable surplus
    total_cold_out = sum(r.quantity for r in cold_recs)
    assert 0 < total_cold_out <= 72

    # Workflow distinction: recommendations are pending, NOT approved or executed, and donor inventory is untouched
    assert all(r.status == TransferStatus.PENDING for r in cold_recs)
    assert all(r.human_approved is False and r.transfer_executed is False for r in cold_recs)
    donor_inv = InventoryRepository(fake_db).get_by_facility_and_medicine(ids["donor"], ids["med_cold"])
    assert donor_inv["quantity_on_hand"] == 160

    # Ambient medicine has no donor -> unmet demand reported cleanly without crash
    amb_summary = next(s for s in res1.solver_summary if s.medicine_id == ids["med_ambient"])
    assert amb_summary.total_unmet_demand > 0
    assert amb_summary.total_units_proposed == 0


def test_infeasible_optimization_and_empty_input_handling(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    svc = RedistributionService(fake_db, reference_date=today)

    # Empty DB -> clean 0 recommendations
    empty_res = svc.optimize_redistribution(RedistributionOptimizeRequest())
    assert empty_res.medicines_evaluated == 0
    assert empty_res.recommendations_created == 0

    # Require full satisfaction when demand > donor surplus -> INFEASIBLE
    ids = _build_edge_case_db(fake_db, today)
    infeasible_res = svc.optimize_redistribution(
        RedistributionOptimizeRequest(
            medicine_id=ids["med_cold"],
            recipient_coverage_days=30,  # demand far exceeds donor's 72 surplus
            require_full_satisfaction=True,
        )
    )
    assert infeasible_res.recommendations_created == 0
    assert infeasible_res.solver_summary[0].solver_status == "INFEASIBLE"
    assert infeasible_res.solver_summary[0].constraints_valid is False


def test_procurement_planning_incoming_supply_and_deduplication(fake_db: FakeDatabase) -> None:
    today = datetime.now(timezone.utc).date()
    ids = _build_edge_case_db(fake_db, today)
    proc_repo = ProcurementRepository(fake_db)

    # Add an ordered incoming PO for Ambient Medicine (50 boxes) and a recommended PO (should NOT be double-counted!)
    proc_repo.upsert_order(
        ProcurementOrderCreate(
            po_number="PO-EXISTING-ORDERED",
            facility_id=ids["rec_no_cold"],
            medicine_id=ids["med_ambient"],
            recommended_qty=50,
            approved_qty=50,
            unit_cost=10.0,
            total_cost=500.0,
            lead_time_days=4,
            expected_delivery_date=today + timedelta(days=2),
            status=ProcurementStatus.ORDERED,
        ).model_dump()
    )
    proc_repo.upsert_order(
        ProcurementOrderCreate(
            po_number="PO-UNAPPROVED-RECOMMENDED",
            facility_id=ids["rec_no_cold"],
            medicine_id=ids["med_ambient"],
            recommended_qty=999,
            approved_qty=None,
            unit_cost=10.0,
            total_cost=9990.0,
            lead_time_days=4,
            expected_delivery_date=today + timedelta(days=4),
            status=ProcurementStatus.RECOMMENDED,
        ).model_dump()
    )

    proc_svc = ProcurementService(fake_db, reference_date=today)
    plan1 = proc_svc.generate_plan(ProcurementPlanRequest(planning_horizon_days=14))
    plan2 = proc_svc.generate_plan(ProcurementPlanRequest(planning_horizon_days=14))

    # Idempotent: re-running same day updates same PO numbers without duplicating records
    assert len(plan1.recommendations) == len(plan2.recommendations)
    amb_rec = next(
        r for r in plan1.recommendations
        if r.facility_id == ids["rec_no_cold"] and r.medicine_id == ids["med_ambient"]
    )
    # Target = safety(20) + 3.0*(4+14)=54 => 74; net = avail(6) + ordered(50) = 56 => recommended = 18
    assert amb_rec.calculation_breakdown["incoming_purchase_orders"] == 50
    assert amb_rec.recommended_qty == 18
    assert amb_rec.urgency == "IMMEDIATE"
    assert amb_rec.recommended_order_date == today


def test_seeded_scenarios_end_to_end_and_api_validation(
    api_client: TestClient,
    fake_db: FakeDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_registry = ModelRegistry(persist_to_disk=False)
    monkeypatch.setattr("app.services.stockout_service._DEFAULT_REGISTRY", test_registry)

    SeedService(fake_db).seed_all()
    fac_a = fake_db.facilities.find_one({"code": "FAC-001"})
    fac_c = fake_db.facilities.find_one({"code": "FAC-003"})
    med_x = fake_db.medicines.find_one({"sku": "MED-001"})
    med_z = fake_db.medicines.find_one({"sku": "MED-003"})
    assert fac_a and fac_c and med_x and med_z

    monkeypatch.setenv("AUTH_SECRET_KEY", "phase4a-test-secret")
    get_settings.cache_clear()
    admin_token = create_signed_token("test-admin", UserRole.ADMIN, [], secret_key="phase4a-test-secret")
    auth_headers = {"Authorization": f"Bearer {admin_token}"}

    # Run ML forecasts for Scenario A/B/C facilities
    for idx, fac_code in enumerate(("FAC-001", "FAC-002", "FAC-003", "FAC-007")):
        fac = fake_db.facilities.find_one({"code": fac_code})
        assert api_client.post(
            "/api/v1/predictions/run",
            json={"facility_id": str(fac["_id"]), "horizons": [7, 14, 30]},
            headers={**auth_headers, "Idempotency-Key": f"phase4a-pred-{idx}"},
        ).status_code == 200

    # Optimize redistribution via API
    opt_resp = api_client.post(
        "/api/v1/redistribution/optimize",
        json={},
        headers={**auth_headers, "Idempotency-Key": "phase4a-opt-key-1"},
    )
    assert opt_resp.status_code == 200
    opt_data = opt_resp.json()
    assert opt_data["data_label"] == "SIMULATED"
    assert opt_data["recommendations_created"] >= 2

    # Scenario A (FAC-001 / MED-001) should receive a transfer recommendation from surplus depot
    med_x_recs = [
        r for r in opt_data["recommendations"]
        if r["medicine_id"] == str(med_x["_id"]) and r["target_facility_id"] == str(fac_a["_id"])
    ]
    assert len(med_x_recs) >= 1
    assert med_x_recs[0]["constraint_validation_status"] == "PASSED"
    assert med_x_recs[0]["human_approved"] is False

    # Scenario C (FAC-003 / MED-003) near-expiry batch (20d) should be rescued toward deficit hospital
    med_z_from_c = [
        r for r in opt_data["recommendations"]
        if r["medicine_id"] == str(med_z["_id"]) and r["source_facility_id"] == str(fac_c["_id"])
    ]
    assert len(med_z_from_c) >= 1
    assert med_z_from_c[0]["expiry_risk_saved"] > 0

    # Retrieval, summary, and detail endpoints for redistribution
    rec_list = api_client.get("/api/v1/redistribution/recommendations?page=1&page_size=5", headers=auth_headers)
    assert rec_list.status_code == 200
    rec_id = rec_list.json()["items"][0]["id"]
    assert api_client.get(f"/api/v1/redistribution/recommendations/{rec_id}", headers=auth_headers).status_code == 200
    assert api_client.get("/api/v1/redistribution/summary", headers=auth_headers).json()["pending_count"] >= 2

    # Procurement planning API
    proc_resp = api_client.post(
        "/api/v1/procurement/plan",
        json={"planning_horizon_days": 14},
        headers={**auth_headers, "Idempotency-Key": "phase4a-proc-key-1"},
    )
    assert proc_resp.status_code == 200
    proc_data = proc_resp.json()
    assert proc_data["recommendations_count"] >= 1
    assert proc_data["data_label"] == "SIMULATED"

    proc_list = api_client.get("/api/v1/procurement/recommendations?page=1&page_size=5", headers=auth_headers)
    assert proc_list.status_code == 200
    po_id = proc_list.json()["items"][0]["id"]
    assert api_client.get(f"/api/v1/procurement/recommendations/{po_id}", headers=auth_headers).status_code == 200
    assert api_client.get("/api/v1/procurement/summary", headers=auth_headers).status_code == 200

    # Audit logs recorded
    assert fake_db.audit_logs.count_documents({"action": "TRANSFER_PROPOSED"}) == 1
    assert fake_db.audit_logs.count_documents({"action": "PO_RECOMMENDED"}) == 1

    # Validation & 404 checks
    assert api_client.get("/api/v1/redistribution/recommendations/bad-id", headers=auth_headers).status_code == 404
    assert api_client.get("/api/v1/procurement/recommendations/bad-id", headers=auth_headers).status_code == 404
    assert (
        api_client.post(
            "/api/v1/redistribution/optimize",
            json={"medicine_id": "bad-med"},
            headers={**auth_headers, "Idempotency-Key": "phase4a-opt-badmed"},
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            "/api/v1/procurement/plan",
            json={"facility_id": "bad-fac"},
            headers={**auth_headers, "Idempotency-Key": "phase4a-proc-badfac"},
        ).status_code
        == 404
    )
    assert (
        api_client.post(
            "/api/v1/redistribution/optimize",
            json={"max_distance_km": -10},
            headers={**auth_headers, "Idempotency-Key": "phase4a-opt-badval"},
        ).status_code
        == 422
    )
