"""Surplus inventory detection service with safety-stock and expiry protection."""

from datetime import date
import logging
import math
from typing import Optional
from pymongo.database import Database

from app.core.config import get_settings
from app.core.exceptions import NotFoundError
from app.models.common import PaginatedResponse
from app.models.surplus import SurplusItem, SurplusOverviewResponse
from app.repositories.consumption_repository import ConsumptionRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.services.expiry_service import ExpiryIntelligenceService
from app.services.inventory_service import InventoryService

logger = logging.getLogger(__name__)


class SurplusDetectionService:
    """Identifies excess usable stock strictly above safety stock and planning demand."""

    def __init__(
        self,
        db: Database,
        reference_date: Optional[date] = None,
    ) -> None:
        self.db = db
        settings = get_settings()
        self.default_horizon_days = settings.surplus_planning_horizon_days
        self.lookback_days = settings.consumption_lookback_days
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.consumption_repo = ConsumptionRepository(db)
        self.expiry_service = ExpiryIntelligenceService(db, reference_date=reference_date)

    def _evaluate_surplus(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        planning_horizon_days: Optional[int] = None,
    ) -> tuple[list[SurplusItem], int]:
        if facility_id and not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if medicine_id and not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        horizon = planning_horizon_days or self.default_horizon_days
        inv_docs = self.inventory_repo.list_all_matching(facility_id=facility_id, medicine_id=medicine_id)
        if not inv_docs:
            return [], horizon

        facilities_map = {f["id"]: f for f in self.facility_repo.list_all(limit=500)}
        medicines_map = {m["id"]: m for m in self.medicine_repo.list_all(limit=500)}
        consumption_map = self.consumption_repo.get_consumption_summary_map(
            facility_id=facility_id,
            medicine_id=medicine_id,
            default_lookback_days=self.lookback_days,
        )
        batch_summary_map = self.expiry_service.get_usable_batch_summary_map()

        results: list[SurplusItem] = []
        for inv in inv_docs:
            fac = facilities_map.get(inv["facility_id"])
            med = medicines_map.get(inv["medicine_id"])
            if not fac or not med:
                continue

            on_hand = int(inv["quantity_on_hand"])
            reserved = int(inv.get("quantity_reserved", 0))
            available = InventoryService.calculate_available_stock(on_hand, reserved)
            safety_stock = int(inv["safety_stock"])

            batch_info = batch_summary_map.get((inv["facility_id"], inv["medicine_id"]))
            if batch_info is not None:
                usable_stock = min(available, batch_info["usable_units"])
                expired_excluded = batch_info["expired_units"]
                near_expiry_usable = min(usable_stock, batch_info["near_expiry_usable_units"])
            else:
                usable_stock = available
                expired_excluded = 0
                near_expiry_usable = 0

            avg_daily = float(
                consumption_map.get((inv["facility_id"], inv["medicine_id"]), {}).get(
                    "avg_daily_consumption", 0.0
                )
            )
            expected_consumption = round(avg_daily * horizon, 2)
            required_planning_stock = round(safety_stock + expected_consumption, 2)

            raw_excess = usable_stock - required_planning_stock
            potential_surplus = max(0, math.floor(raw_excess))

            # Strictly protect safety stock: never recommend transferring below safety_stock
            max_above_safety = max(0, usable_stock - safety_stock)
            transferable_surplus = min(potential_surplus, max_above_safety)
            has_surplus = transferable_surplus > 0
            est_value = round(transferable_surplus * float(med["unit_cost"]), 2)

            if has_surplus:
                explanation = (
                    f"Usable non-expired stock ({usable_stock} {med['unit']}) exceeds safety stock "
                    f"({safety_stock}) + {horizon}-day expected consumption ({expected_consumption}) "
                    f"by {transferable_surplus} units (near-expiry usable: {near_expiry_usable}). "
                    f"Planning indicator only; requires human approval before transfer."
                )
            else:
                explanation = (
                    f"No transferable surplus: usable non-expired stock ({usable_stock}) does not exceed "
                    f"required planning stock ({required_planning_stock}: safety={safety_stock} + "
                    f"{horizon}-day demand={expected_consumption})."
                )

            results.append(
                SurplusItem(
                    facility_id=inv["facility_id"],
                    facility_code=fac["code"],
                    facility_name=fac["name"],
                    region=fac["region"],
                    medicine_id=inv["medicine_id"],
                    medicine_sku=med["sku"],
                    medicine_name=med["name"],
                    unit=med["unit"],
                    available_stock=available,
                    usable_non_expired_stock=usable_stock,
                    reserved_stock=reserved,
                    expired_stock_excluded=expired_excluded,
                    near_expiry_usable_units=near_expiry_usable,
                    avg_daily_consumption=avg_daily,
                    safety_stock=safety_stock,
                    planning_horizon_days=horizon,
                    expected_horizon_consumption=expected_consumption,
                    required_planning_stock=required_planning_stock,
                    potential_surplus_units=potential_surplus,
                    transferable_surplus_units=transferable_surplus,
                    estimated_surplus_value=est_value,
                    has_surplus=has_surplus,
                    explanation=explanation,
                )
            )

        results.sort(key=lambda s: (s.transferable_surplus_units, s.near_expiry_usable_units), reverse=True)
        return results, horizon

    def get_surplus_overview(
        self,
        planning_horizon_days: Optional[int] = None,
        top_limit: int = 10,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> SurplusOverviewResponse:
        items, horizon = self._evaluate_surplus(planning_horizon_days=planning_horizon_days)
        if allowed_facility_ids is not None:
            items = [i for i in items if i.facility_id in allowed_facility_ids]
        surplus_only = [i for i in items if i.has_surplus]
        facilities_with_surplus = len({i.facility_id for i in surplus_only})
        logger.info(
            "Evaluated surplus across %d inventory records (%d surplus items)",
            len(items),
            len(surplus_only),
        )
        return SurplusOverviewResponse(
            planning_horizon_days=horizon,
            total_inventory_records_evaluated=len(items),
            surplus_records_count=len(surplus_only),
            facilities_with_surplus_count=facilities_with_surplus,
            total_potential_surplus_units=sum(i.potential_surplus_units for i in surplus_only),
            total_transferable_surplus_units=sum(i.transferable_surplus_units for i in surplus_only),
            total_near_expiry_surplus_units=sum(
                min(i.transferable_surplus_units, i.near_expiry_usable_units) for i in surplus_only
            ),
            total_estimated_surplus_value=round(sum(i.estimated_surplus_value for i in surplus_only), 2),
            top_surplus_items=surplus_only[:top_limit],
        )

    def list_facility_surplus(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        planning_horizon_days: Optional[int] = None,
        only_surplus: bool = True,
        page: int = 1,
        page_size: int = 50,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> PaginatedResponse[SurplusItem]:
        items, _ = self._evaluate_surplus(
            facility_id=facility_id,
            medicine_id=medicine_id,
            planning_horizon_days=planning_horizon_days,
        )
        if allowed_facility_ids is not None:
            items = [i for i in items if i.facility_id in allowed_facility_ids]
        if only_surplus:
            items = [i for i in items if i.has_surplus]
        total = len(items)
        start_idx = (page - 1) * page_size
        paged = items[start_idx : start_idx + page_size]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[SurplusItem](
            items=paged,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )
