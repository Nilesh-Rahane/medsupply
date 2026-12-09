"""Reproducible, idempotent synthetic data generator (all records labeled SIMULATED)."""

from datetime import date, datetime, timedelta, timezone
import random
from typing import Any, Optional
from pymongo.database import Database

from app.models.common import (
    AuditAction,
    BatchStatus,
    FacilityType,
    MedicineCategory,
    ProcurementStatus,
    SeedSummaryResponse,
)
from app.models.consumption import ConsumptionHistoryCreate
from app.models.expiry import ExpiryBatchCreate
from app.models.facility import FacilityCreate
from app.models.inventory import InventoryCreate
from app.models.medicine import MedicineCreate
from app.models.procurement import ProcurementOrderCreate
from app.repositories.consumption_repository import ConsumptionRepository
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.procurement_repository import ProcurementRepository
from app.services.audit_service import AuditService


class SeedService:
    """Seeds internally consistent, reproducible simulated healthcare supply-chain data."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.expiry_repo = ExpiryRepository(db)
        self.consumption_repo = ConsumptionRepository(db)
        self.procurement_repo = ProcurementRepository(db)
        self.audit_service = AuditService(db)

    def seed_all(
        self,
        actor: str = "admin",
        dry_run: bool = False,
        overwrite_existing: bool = False,
        reference_date: Optional[date] = None,
    ) -> SeedSummaryResponse:
        rng = random.Random(42)
        today = reference_date or datetime.now(timezone.utc).date()
        now = datetime.now(timezone.utc)

        existing_facilities_by_code = {f["code"]: f for f in self.facility_repo.list_all(limit=1000)}
        existing_medicines_by_sku = {m["sku"]: m for m in self.medicine_repo.list_all(limit=1000)}
        existing_inventory_by_pair = {
            (i["facility_id"], i["medicine_id"]): i for i in self.inventory_repo.list_all(limit=5000)
        }
        existing_batches_by_key = {
            (b["facility_id"], b["medicine_id"], b["batch_number"]): b
            for b in self.expiry_repo.list_all(limit=10000)
        }
        existing_consumption_keys = {
            (
                doc.get("facility_id"),
                doc.get("medicine_id"),
                (
                    doc.get("date").date().isoformat()
                    if isinstance(doc.get("date"), datetime)
                    else (
                        doc.get("date").isoformat()
                        if isinstance(doc.get("date"), date)
                        else str(doc.get("date"))[:10]
                    )
                ),
            )
            for doc in self.consumption_repo.list_all(limit=20000)
        }
        existing_orders_by_po = {o["po_number"]: o for o in self.procurement_repo.list_all(limit=5000)}

        planned_inserts = {
            "facilities": 0,
            "medicines": 0,
            "inventory": 0,
            "expiry_batches": 0,
            "consumption_history": 0,
            "procurement_orders": 0,
        }
        existing_counts = {
            "facilities": 0,
            "medicines": 0,
            "inventory": 0,
            "expiry_batches": 0,
            "consumption_history": 0,
            "procurement_orders": 0,
        }
        skipped_existing = {k: 0 for k in planned_inserts}
        overwritten_records = {k: 0 for k in planned_inserts}
        conflicts: list[str] = []

        facilities_spec = [
            ("FAC-001", "Metro General Hospital", FacilityType.HOSPITAL, "Metro Central", 40.7128, -74.0060, 15000, True),
            ("FAC-002", "North Valley Regional Depot", FacilityType.WAREHOUSE, "North Valley", 40.8501, -73.8662, 40000, True),
            ("FAC-003", "Eastside Community Hospital", FacilityType.HOSPITAL, "Eastside", 40.7484, -73.8200, 12000, True),
            ("FAC-004", "South Coast Medical Center", FacilityType.HOSPITAL, "South Coast", 40.6331, -74.0167, 14000, True),
            ("FAC-005", "Riverside Rural Clinic", FacilityType.CLINIC, "North Valley", 40.9115, -73.9020, 3500, False),
            ("FAC-006", "Harborview Urgent Care", FacilityType.CLINIC, "South Coast", 40.6500, -73.9496, 4500, True),
            ("FAC-007", "Central Logistics Hub", FacilityType.WAREHOUSE, "Metro Central", 40.7580, -73.9855, 50000, True),
            ("FAC-008", "Pinecrest District Clinic", FacilityType.CLINIC, "Eastside", 40.7795, -73.7800, 3000, False),
            ("FAC-009", "Summit Teaching Hospital", FacilityType.HOSPITAL, "Metro Central", 40.7903, -73.9524, 18000, True),
        ]

        facility_map: dict[str, dict[str, Any]] = {}
        for code, name, ftype, region, lat, lng, cap, cold in facilities_spec:
            model = FacilityCreate(
                code=code,
                name=name,
                type=ftype,
                region=region,
                coordinates={"lat": lat, "lng": lng},
                storage_capacity_units=cap,
                cold_chain_capable=cold,
            )
            existing_fac = existing_facilities_by_code.get(code)
            if existing_fac is not None:
                existing_counts["facilities"] += 1
                conflicts.append(f"facilities:{code}")
                if dry_run or not overwrite_existing:
                    skipped_existing["facilities"] += 1
                    facility_map[code] = existing_fac
                else:
                    saved = self.facility_repo.upsert_facility(model.model_dump())
                    overwritten_records["facilities"] += 1
                    facility_map[code] = saved
            else:
                planned_inserts["facilities"] += 1
                if dry_run:
                    facility_map[code] = {"id": f"DRYRUN-{code}", **model.model_dump()}
                else:
                    saved = self.facility_repo.upsert_facility(model.model_dump())
                    facility_map[code] = saved

        medicines_spec = [
            ("MED-001", "Insulin Glargine 100U/mL", "Insulin Glargine", MedicineCategory.ENDOCRINE, "vials", True, True, 28.50, 5, 365),
            ("MED-002", "Amoxicillin 500mg", "Amoxicillin", MedicineCategory.ANTIBIOTIC, "boxes", True, False, 12.00, 4, 730),
            ("MED-003", "Ceftriaxone 1g IV", "Ceftriaxone Sodium", MedicineCategory.ANTIBIOTIC, "vials", True, False, 9.75, 5, 540),
            ("MED-004", "Epinephrine 1mg/mL", "Epinephrine", MedicineCategory.EMERGENCY, "ampoules", True, False, 15.20, 3, 365),
            ("MED-005", "Heparin Sodium 5000U/mL", "Heparin", MedicineCategory.CARDIOVASCULAR, "vials", True, False, 18.40, 5, 540),
            ("MED-006", "Salbutamol Inhaler 100mcg", "Albuterol", MedicineCategory.RESPIRATORY, "inhalers", True, False, 14.00, 6, 730),
            ("MED-007", "Normal Saline 0.9% 1L", "Sodium Chloride", MedicineCategory.IV_FLUID, "bags", True, False, 4.25, 3, 730),
            ("MED-008", "Paracetamol 500mg", "Acetaminophen", MedicineCategory.ANALGESIC, "boxes", False, False, 3.80, 3, 1095),
            ("MED-009", "MMR Vaccine Dose", "Measles-Mumps-Rubella", MedicineCategory.VACCINE, "doses", True, True, 24.00, 7, 365),
            ("MED-010", "Metformin 500mg", "Metformin HCl", MedicineCategory.ENDOCRINE, "boxes", False, False, 5.50, 4, 1095),
            ("MED-011", "Azithromycin 250mg", "Azithromycin", MedicineCategory.ANTIBIOTIC, "boxes", False, False, 11.20, 5, 730),
            ("MED-012", "Atropine Sulfate 1mg", "Atropine", MedicineCategory.EMERGENCY, "ampoules", True, False, 13.60, 4, 540),
            ("MED-013", "Ringer's Lactate 500mL", "Lactated Ringer's", MedicineCategory.IV_FLUID, "bags", False, False, 4.90, 4, 730),
            ("MED-014", "Morphine Sulfate 10mg/mL", "Morphine", MedicineCategory.ANALGESIC, "ampoules", True, False, 19.50, 6, 540),
            ("MED-015", "Sterile Surgical Gloves", "Nitrile Sterile Gloves", MedicineCategory.CONSUMABLE, "boxes", False, False, 8.75, 3, 1460),
        ]

        medicine_map: dict[str, dict[str, Any]] = {}
        for sku, name, generic, cat, unit, crit, cold, cost, lead, shelf in medicines_spec:
            model = MedicineCreate(
                sku=sku,
                name=name,
                generic_name=generic,
                category=cat,
                unit=unit,
                is_critical=crit,
                requires_cold_chain=cold,
                unit_cost=cost,
                default_lead_time_days=lead,
                shelf_life_days=shelf,
            )
            existing_med = existing_medicines_by_sku.get(sku)
            if existing_med is not None:
                existing_counts["medicines"] += 1
                conflicts.append(f"medicines:{sku}")
                if dry_run or not overwrite_existing:
                    skipped_existing["medicines"] += 1
                    medicine_map[sku] = existing_med
                else:
                    saved = self.medicine_repo.upsert_medicine(model.model_dump())
                    overwritten_records["medicines"] += 1
                    medicine_map[sku] = saved
            else:
                planned_inserts["medicines"] += 1
                if dry_run:
                    medicine_map[sku] = {"id": f"DRYRUN-{sku}", **model.model_dump()}
                else:
                    saved = self.medicine_repo.upsert_medicine(model.model_dump())
                    medicine_map[sku] = saved

        # Explicit scenario & realistic network allocation pairs:
        # (fac_code, med_sku, batch_specs[(qty, days_to_expiry)], safety_stock, reorder_point, max_cap, base_daily_burn)
        pair_configs: list[tuple[str, str, list[tuple[int, int]], int, int, int, float]] = [
            # Scenario A: Facility A has only 5 units of Medicine X and will run out soon
            ("FAC-001", "MED-001", [(5, 95)], 35, 50, 400, 4.5),
            # Scenario B: Facility B has 100 units of Medicine X above safety threshold
            ("FAC-002", "MED-001", [(60, 120), (40, 240)], 30, 45, 800, 3.0),
            # Scenario C: Facility C has Medicine Z surplus (240 units, including near-expiry batch)
            ("FAC-003", "MED-003", [(70, 20), (170, 210)], 45, 65, 600, 4.0),
            # Additional shortages, surpluses, and near-expiry situations across the network
            ("FAC-001", "MED-002", [(95, 180), (45, 22)], 40, 60, 600, 6.0),
            ("FAC-001", "MED-003", [(14, 150)], 30, 45, 500, 5.2),
            ("FAC-001", "MED-004", [(28, 110)], 20, 30, 300, 2.2),
            ("FAC-001", "MED-007", [(220, 300)], 80, 120, 1200, 14.0),
            ("FAC-002", "MED-002", [(320, 260), (90, 25)], 70, 110, 1500, 7.5),
            ("FAC-002", "MED-004", [(180, 190)], 40, 60, 800, 3.2),
            ("FAC-002", "MED-005", [(150, 200)], 35, 55, 700, 4.1),
            ("FAC-002", "MED-009", [(260, 140), (40, 16)], 60, 90, 1000, 5.5),
            ("FAC-003", "MED-001", [(18, 90)], 25, 40, 350, 3.8),
            ("FAC-003", "MED-006", [(90, 220)], 30, 45, 450, 3.4),
            ("FAC-003", "MED-008", [(160, 420)], 50, 80, 900, 8.2),
            ("FAC-003", "MED-010", [(140, 380)], 40, 65, 700, 6.1),
            ("FAC-004", "MED-001", [(42, 160)], 30, 45, 450, 3.5),
            ("FAC-004", "MED-003", [(12, 85)], 35, 50, 500, 4.8),
            ("FAC-004", "MED-005", [(64, 175)], 25, 40, 400, 3.1),
            ("FAC-004", "MED-011", [(85, 290), (25, 18)], 30, 45, 500, 4.0),
            ("FAC-004", "MED-014", [(36, 130)], 20, 30, 300, 2.4),
            ("FAC-005", "MED-002", [(8, 120)], 25, 40, 300, 4.6),
            ("FAC-005", "MED-006", [(35, 200)], 15, 25, 250, 1.8),
            ("FAC-005", "MED-007", [(90, 340)], 35, 55, 500, 6.5),
            ("FAC-005", "MED-008", [(110, 450)], 30, 45, 500, 5.2),
            ("FAC-005", "MED-015", [(75, 600)], 25, 40, 400, 3.0),
            ("FAC-006", "MED-001", [(22, 110)], 20, 30, 300, 2.5),
            ("FAC-006", "MED-004", [(4, 95)], 18, 28, 250, 2.4),
            ("FAC-006", "MED-009", [(32, 180)], 15, 25, 250, 2.0),
            ("FAC-006", "MED-012", [(26, 210)], 12, 20, 200, 1.5),
            ("FAC-006", "MED-013", [(85, 280)], 30, 45, 450, 5.0),
            ("FAC-007", "MED-001", [(140, 220)], 40, 65, 1000, 3.2),
            ("FAC-007", "MED-003", [(310, 260), (50, 24)], 60, 95, 1500, 4.5),
            ("FAC-007", "MED-004", [(210, 240)], 45, 70, 1000, 2.8),
            ("FAC-007", "MED-007", [(620, 400)], 120, 180, 3000, 12.0),
            ("FAC-007", "MED-015", [(480, 720)], 100, 150, 2500, 9.0),
            ("FAC-008", "MED-002", [(48, 195)], 20, 30, 300, 2.7),
            ("FAC-008", "MED-008", [(19, 14)], 25, 40, 350, 4.4),
            ("FAC-008", "MED-010", [(64, 330)], 20, 35, 350, 3.1),
            ("FAC-008", "MED-011", [(38, 260)], 15, 25, 300, 2.2),
            ("FAC-008", "MED-013", [(52, 310)], 20, 35, 350, 3.3),
            ("FAC-009", "MED-001", [(30, 105)], 35, 50, 500, 4.2),
            ("FAC-009", "MED-005", [(9, 90)], 30, 45, 450, 3.9),
            ("FAC-009", "MED-009", [(115, 155)], 35, 55, 600, 4.3),
            ("FAC-009", "MED-012", [(44, 230)], 20, 30, 350, 2.1),
            ("FAC-009", "MED-014", [(58, 190)], 25, 40, 400, 2.8),
        ]

        inventory_count = 0
        batches_count = 0
        consumption_payloads: list[dict[str, Any]] = []

        for fac_code, med_sku, batch_specs, safety_stock, reorder_point, max_cap, base_burn in pair_configs:
            fac = facility_map[fac_code]
            med = medicine_map[med_sku]
            total_qty = sum(qty for qty, _ in batch_specs)

            inv_model = InventoryCreate(
                facility_id=fac["id"],
                medicine_id=med["id"],
                quantity_on_hand=total_qty,
                quantity_reserved=0,
                safety_stock=safety_stock,
                reorder_point=reorder_point,
                max_capacity=max_cap,
                lead_time_days=med["default_lead_time_days"],
            )
            existing_inv = existing_inventory_by_pair.get((fac["id"], med["id"]))
            if existing_inv is not None:
                existing_counts["inventory"] += 1
                conflicts.append(f"inventory:{fac_code}:{med_sku}")
                if dry_run or not overwrite_existing:
                    skipped_existing["inventory"] += 1
                    saved_inv = existing_inv
                else:
                    saved_inv = self.inventory_repo.upsert_inventory(inv_model.model_dump())
                    overwritten_records["inventory"] += 1
            else:
                planned_inserts["inventory"] += 1
                if dry_run:
                    saved_inv = {"id": f"DRYRUN-INV-{fac_code}-{med_sku}", **inv_model.model_dump()}
                else:
                    saved_inv = self.inventory_repo.upsert_inventory(inv_model.model_dump())
            inventory_count += 1

            for idx, (qty, days_to_expiry) in enumerate(batch_specs, start=1):
                exp_date = today + timedelta(days=days_to_expiry)
                mfg_date = exp_date - timedelta(days=med["shelf_life_days"])
                if days_to_expiry <= 0:
                    b_status = BatchStatus.EXPIRED
                elif days_to_expiry <= 30:
                    b_status = BatchStatus.NEAR_EXPIRY
                else:
                    b_status = BatchStatus.ACTIVE

                batch_num = f"BATCH-{fac_code}-{med_sku}-{idx:02d}"
                batch_model = ExpiryBatchCreate(
                    batch_number=batch_num,
                    facility_id=fac["id"],
                    medicine_id=med["id"],
                    inventory_id=saved_inv["id"],
                    quantity=qty,
                    reserved_quantity=0,
                    manufacture_date=mfg_date,
                    expiry_date=exp_date,
                    unit_cost=med["unit_cost"],
                    status=b_status,
                )
                existing_batch = existing_batches_by_key.get((fac["id"], med["id"], batch_num))
                if existing_batch is not None:
                    existing_counts["expiry_batches"] += 1
                    conflicts.append(f"expiry_batches:{batch_num}")
                    if dry_run or not overwrite_existing:
                        skipped_existing["expiry_batches"] += 1
                    else:
                        self.expiry_repo.upsert_batch(batch_model.model_dump())
                        overwritten_records["expiry_batches"] += 1
                else:
                    planned_inserts["expiry_batches"] += 1
                    if not dry_run:
                        self.expiry_repo.upsert_batch(batch_model.model_dump())
                batches_count += 1

            # 120 days of reproducible consumption history
            pair_existing_consumption = False
            for day_offset in range(120, 0, -1):
                hist_date = today - timedelta(days=day_offset)
                dow = hist_date.weekday()
                weekend_factor = 0.85 if dow >= 5 else 1.05
                trend_factor = 1.0 + ((120 - day_offset) / 120.0) * 0.08
                noise = rng.uniform(0.82, 1.18)
                units = round(max(0.5, base_burn * weekend_factor * trend_factor * noise), 2)

                c_model = ConsumptionHistoryCreate(
                    facility_id=fac["id"],
                    medicine_id=med["id"],
                    date=hist_date,
                    units_consumed=units,
                    stockout_occurred=False,
                    day_of_week=dow,
                    seasonal_index=round(weekend_factor, 2),
                )
                c_key = (fac["id"], med["id"], hist_date.isoformat())
                if c_key in existing_consumption_keys:
                    existing_counts["consumption_history"] += 1
                    pair_existing_consumption = True
                    if dry_run or not overwrite_existing:
                        skipped_existing["consumption_history"] += 1
                    else:
                        consumption_payloads.append(c_model.model_dump())
                        overwritten_records["consumption_history"] += 1
                else:
                    planned_inserts["consumption_history"] += 1
                    if not dry_run:
                        consumption_payloads.append(c_model.model_dump())
            if pair_existing_consumption:
                conflicts.append(f"consumption_history:{fac_code}:{med_sku}")

        if dry_run:
            consumption_count = planned_inserts["consumption_history"] + existing_counts["consumption_history"]
        else:
            upserted_consumption = (
                self.consumption_repo.bulk_upsert_records(consumption_payloads)
                if consumption_payloads
                else 0
            )
            consumption_count = upserted_consumption + skipped_existing["consumption_history"]

        # Incoming & recommended procurement orders
        po_specs = [
            ("PO-SIM-2026-001", "FAC-001", "MED-001", 80, 80, ProcurementStatus.ORDERED, 3),
            ("PO-SIM-2026-002", "FAC-005", "MED-002", 90, 90, ProcurementStatus.ORDERED, 2),
            ("PO-SIM-2026-003", "FAC-006", "MED-004", 50, None, ProcurementStatus.RECOMMENDED, 4),
            ("PO-SIM-2026-004", "FAC-009", "MED-005", 70, None, ProcurementStatus.RECOMMENDED, 5),
        ]
        po_count = 0
        for po_num, fac_code, med_sku, rec_qty, app_qty, status_val, eta_days in po_specs:
            fac = facility_map[fac_code]
            med = medicine_map[med_sku]
            effective_qty = app_qty if app_qty is not None else rec_qty
            po_model = ProcurementOrderCreate(
                po_number=po_num,
                facility_id=fac["id"],
                medicine_id=med["id"],
                recommended_qty=rec_qty,
                approved_qty=app_qty,
                unit_cost=med["unit_cost"],
                total_cost=round(effective_qty * med["unit_cost"], 2),
                lead_time_days=med["default_lead_time_days"],
                expected_delivery_date=today + timedelta(days=eta_days),
                calculation_breakdown={
                    "source": "SIMULATED_SEED",
                    "safety_stock_target": True,
                },
                status=status_val,
            )
            existing_po = existing_orders_by_po.get(po_num)
            if existing_po is not None:
                existing_counts["procurement_orders"] += 1
                conflicts.append(f"procurement_orders:{po_num}")
                if dry_run or not overwrite_existing:
                    skipped_existing["procurement_orders"] += 1
                else:
                    self.procurement_repo.upsert_order(po_model.model_dump())
                    overwritten_records["procurement_orders"] += 1
            else:
                planned_inserts["procurement_orders"] += 1
                if not dry_run:
                    self.procurement_repo.upsert_order(po_model.model_dump())
            po_count += 1

        summary = SeedSummaryResponse(
            status="dry_run" if dry_run else "seeded",
            data_label="SIMULATED",
            dry_run=dry_run,
            overwrite_existing=overwrite_existing,
            facilities_count=len(facility_map),
            medicines_count=len(medicine_map),
            inventory_count=inventory_count,
            batches_count=batches_count,
            consumption_records_count=consumption_count,
            procurement_orders_count=po_count,
            planned_inserts=planned_inserts,
            existing_records=existing_counts,
            skipped_existing=skipped_existing,
            overwritten_records=overwritten_records,
            conflicts=conflicts,
            scenarios_seeded=[
                "Scenario A: FAC-001 holds 5 units of MED-001 (~1.1 days remaining, critical shortage risk)",
                "Scenario B: FAC-002 holds 100 units of MED-001 (above safety stock 30)",
                "Scenario C: FAC-003 holds 240 units of MED-003 surplus (including 70 units expiring in 20 days)",
            ],
            timestamp=now,
        )

        if not dry_run:
            self.audit_service.record_action(
                actor=actor,
                action=AuditAction.SEED_EXECUTED,
                entity_type="system",
                entity_id="seed_all",
                after_state=summary.model_dump(mode="json"),
                metadata={
                    "data_label": "SIMULATED",
                    "overwrite_existing": overwrite_existing,
                },
            )
        return summary
