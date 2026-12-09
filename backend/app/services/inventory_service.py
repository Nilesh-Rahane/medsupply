"""Deterministic inventory and consumption calculation service."""

from dataclasses import dataclass
from datetime import date
import math
from typing import Any, Optional
from pymongo.database import Database

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.models.common import AuditAction, PaginatedResponse, RiskLevel
from app.models.inventory import (
    FacilityInventoryResponse,
    InventoryEnrichedItem,
    InventoryResponse,
)
from app.repositories.consumption_repository import ConsumptionRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.services.audit_service import AuditService


@dataclass(frozen=True)
class StockRiskThresholds:
    """Configurable day-of-inventory thresholds for stock risk classification."""

    critical_days: float = 3.0
    high_days: float = 7.0
    watch_days: float = 14.0


class InventoryService:
    """Deterministic inventory rules, stock availability, and consumption metrics."""

    def __init__(
        self,
        db: Database,
        thresholds: Optional[StockRiskThresholds] = None,
    ) -> None:
        self.db = db
        settings = get_settings()
        self.thresholds = thresholds or StockRiskThresholds(
            critical_days=settings.stock_critical_days,
            high_days=settings.stock_high_days,
            watch_days=settings.stock_watch_days,
        )
        self.default_lookback_days = settings.consumption_lookback_days
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.consumption_repo = ConsumptionRepository(db)
        self.audit_service = AuditService(db)

    @staticmethod
    def calculate_available_stock(quantity_on_hand: int, quantity_reserved: int) -> int:
        """Compute non-negative available stock excluding reserved units."""
        if quantity_on_hand < 0 or quantity_reserved < 0:
            raise ValidationDomainError("Inventory quantities cannot be negative.")
        if quantity_reserved > quantity_on_hand:
            raise ValidationDomainError("Reserved quantity cannot exceed quantity on hand.")
        return quantity_on_hand - quantity_reserved

    @staticmethod
    def estimate_days_of_inventory_remaining(
        available_stock: int,
        avg_daily_consumption: float,
    ) -> Optional[float]:
        """Estimate days of inventory remaining; returns None safely when consumption is zero."""
        if available_stock < 0:
            raise ValidationDomainError("Available stock cannot be negative.")
        if avg_daily_consumption <= 0 or math.isnan(avg_daily_consumption) or math.isinf(avg_daily_consumption):
            return None
        days = available_stock / avg_daily_consumption
        if math.isnan(days) or math.isinf(days):
            return None
        return round(days, 2)

    def classify_stock_status(
        self,
        available_stock: int,
        safety_stock: int,
        days_remaining: Optional[float],
        thresholds: Optional[StockRiskThresholds] = None,
    ) -> RiskLevel:
        """Classify calculated risk level using configurable day thresholds."""
        cfg = thresholds or self.thresholds
        if available_stock <= 0:
            return RiskLevel.CRITICAL
        if days_remaining is not None:
            if days_remaining < cfg.critical_days:
                return RiskLevel.CRITICAL
            if days_remaining < cfg.high_days:
                return RiskLevel.HIGH
            if days_remaining < cfg.watch_days:
                return RiskLevel.WATCH
            return RiskLevel.HEALTHY
        # Zero consumption fallback: evaluate against safety stock safely without Inf/NaN
        if available_stock <= safety_stock:
            return RiskLevel.HIGH
        return RiskLevel.HEALTHY

    def calculate_average_daily_consumption(
        self,
        facility_id: str,
        medicine_id: str,
        days: Optional[int] = None,
    ) -> float:
        lookback = days or self.default_lookback_days
        return self.consumption_repo.get_average_daily_consumption(
            facility_id=facility_id,
            medicine_id=medicine_id,
            days=lookback,
        )

    def enrich_inventory_records(
        self,
        inventory_docs: list[dict[str, Any]],
        facilities_map: dict[str, dict[str, Any]],
        medicines_map: dict[str, dict[str, Any]],
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> list[InventoryEnrichedItem]:
        """Enrich inventory records in batch (zero N+1 queries)."""
        if not inventory_docs:
            return []
        if start_date and end_date and start_date > end_date:
            raise ValidationDomainError("start_date cannot be after end_date.")

        consumption_map = self.consumption_repo.get_consumption_summary_map(
            start_date=start_date,
            end_date=end_date,
            default_lookback_days=self.default_lookback_days,
        )

        enriched: list[InventoryEnrichedItem] = []
        for inv in inventory_docs:
            fac = facilities_map.get(inv["facility_id"])
            med = medicines_map.get(inv["medicine_id"])
            if not fac or not med:
                continue

            on_hand = int(inv["quantity_on_hand"])
            reserved = int(inv.get("quantity_reserved", 0))
            available = self.calculate_available_stock(on_hand, reserved)
            c_stats = consumption_map.get((inv["facility_id"], inv["medicine_id"]), {})
            avg_daily = float(c_stats.get("avg_daily_consumption", 0.0))
            days_remaining = self.estimate_days_of_inventory_remaining(available, avg_daily)
            stock_status = self.classify_stock_status(
                available_stock=available,
                safety_stock=int(inv["safety_stock"]),
                days_remaining=days_remaining,
            )

            enriched.append(
                InventoryEnrichedItem(
                    id=inv["id"],
                    facility_id=inv["facility_id"],
                    facility_code=fac["code"],
                    facility_name=fac["name"],
                    region=fac["region"],
                    medicine_id=inv["medicine_id"],
                    medicine_sku=med["sku"],
                    medicine_name=med["name"],
                    category=med["category"],
                    unit=med["unit"],
                    is_critical=bool(med["is_critical"]),
                    requires_cold_chain=bool(med["requires_cold_chain"]),
                    quantity_on_hand=on_hand,
                    quantity_reserved=reserved,
                    available_quantity=available,
                    safety_stock=int(inv["safety_stock"]),
                    reorder_point=int(inv["reorder_point"]),
                    max_capacity=int(inv["max_capacity"]),
                    lead_time_days=int(inv["lead_time_days"]),
                    avg_daily_consumption=avg_daily,
                    days_of_inventory_remaining=days_remaining,
                    stock_status=stock_status,
                    indicator_type="calculated_risk_indicator",
                    is_simulated=bool(inv.get("is_simulated", True)),
                    data_label=str(inv.get("data_label", "SIMULATED")),
                    last_updated_at=inv["last_updated_at"],
                )
            )
        return enriched

    def list_inventory(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> PaginatedResponse[InventoryEnrichedItem]:
        if facility_id and not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if medicine_id and not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        if allowed_facility_ids is not None:
            all_docs = self.inventory_repo.list_all_matching(
                facility_id=facility_id,
                medicine_id=medicine_id,
            )
            filtered = [d for d in all_docs if d.get("facility_id") in allowed_facility_ids]
            total = len(filtered)
            start_idx = (page - 1) * page_size
            docs = filtered[start_idx : start_idx + page_size]
        else:
            docs, total = self.inventory_repo.list_inventory(
                facility_id=facility_id,
                medicine_id=medicine_id,
                page=page,
                page_size=page_size,
            )
        facilities_map = {f["id"]: f for f in self.facility_repo.list_all(limit=500)}
        medicines_map = {m["id"]: m for m in self.medicine_repo.list_all(limit=500)}
        enriched = self.enrich_inventory_records(docs, facilities_map, medicines_map)

        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[InventoryEnrichedItem](
            items=enriched,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_inventory_by_facility(self, facility_id: str) -> FacilityInventoryResponse:
        facility = self.facility_repo.get_by_id(facility_id)
        if not facility:
            raise NotFoundError(f"Facility '{facility_id}' not found")

        docs = self.inventory_repo.list_all(query={"facility_id": facility_id}, limit=500)
        medicines_map = {m["id"]: m for m in self.medicine_repo.list_all(limit=500)}
        items = self.enrich_inventory_records(docs, {facility["id"]: facility}, medicines_map)

        return FacilityInventoryResponse(
            facility_id=facility["id"],
            facility_code=facility["code"],
            facility_name=facility["name"],
            region=facility["region"],
            facility_type=facility["type"],
            cold_chain_capable=bool(facility["cold_chain_capable"]),
            total_skus=len(items),
            total_units_on_hand=sum(i.quantity_on_hand for i in items),
            total_available_units=sum(i.available_quantity for i in items),
            critical_items_count=sum(1 for i in items if i.stock_status == RiskLevel.CRITICAL),
            items=items,
        )

    def get_inventory_by_medicine(
        self,
        medicine_id: str,
        page: int = 1,
        page_size: int = 50,
    ) -> PaginatedResponse[InventoryEnrichedItem]:
        return self.list_inventory(medicine_id=medicine_id, page=page, page_size=page_size)

    def validate_stock_availability(
        self,
        facility_id: str,
        medicine_id: str,
        requested_quantity: int,
    ) -> InventoryResponse:
        if requested_quantity <= 0:
            raise ValidationDomainError("Requested quantity must be greater than zero.")
        if not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        inv = self.inventory_repo.get_by_facility_and_medicine(facility_id, medicine_id)
        if not inv:
            raise NotFoundError(
                f"Inventory record not found for facility '{facility_id}' and medicine '{medicine_id}'"
            )

        available = self.calculate_available_stock(
            int(inv["quantity_on_hand"]),
            int(inv.get("quantity_reserved", 0)),
        )
        if available < requested_quantity:
            raise ValidationDomainError(
                f"Insufficient available stock: requested {requested_quantity}, available {available}."
            )
        return InventoryResponse(**inv, available_quantity=available)

    def adjust_stock(
        self,
        facility_id: str,
        medicine_id: str,
        quantity_delta: int,
        actor: str = "system",
        reason: str = "manual_adjustment",
    ) -> InventoryResponse:
        if not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        inv = self.inventory_repo.get_by_facility_and_medicine(facility_id, medicine_id)
        if not inv:
            raise NotFoundError(
                f"Inventory record not found for facility '{facility_id}' and medicine '{medicine_id}'"
            )

        current_on_hand = int(inv["quantity_on_hand"])
        current_reserved = int(inv.get("quantity_reserved", 0))
        new_on_hand = current_on_hand + quantity_delta

        if new_on_hand < 0:
            raise ValidationDomainError(
                f"Inventory cannot become negative (current={current_on_hand}, delta={quantity_delta})."
            )
        if new_on_hand < current_reserved:
            raise ValidationDomainError(
                f"Inventory on hand ({new_on_hand}) cannot drop below reserved quantity ({current_reserved})."
            )

        updated = self.inventory_repo.update_quantities(
            inventory_id=inv["id"],
            quantity_on_hand=new_on_hand,
            quantity_reserved=current_reserved,
        )
        if not updated:
            raise NotFoundError(f"Inventory record '{inv['id']}' not found during update")

        available = self.calculate_available_stock(new_on_hand, current_reserved)
        self.audit_service.record_action(
            actor=actor,
            action=AuditAction.INVENTORY_ADJUSTED,
            entity_type="inventory",
            entity_id=updated["id"],
            before_state={"quantity_on_hand": current_on_hand, "quantity_reserved": current_reserved},
            after_state={"quantity_on_hand": new_on_hand, "quantity_reserved": current_reserved},
            metadata={"reason": reason, "quantity_delta": quantity_delta},
        )
        return InventoryResponse(**updated, available_quantity=available)
