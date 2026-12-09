"""Inventory and consumption analytics service backed by MongoDB aggregations."""

from datetime import date
import logging
import math
from typing import Any, Optional
from pymongo.database import Database

from app.core.exceptions import NotFoundError, ValidationDomainError
from app.models.analytics import (
    AnalyticsOverviewResponse,
    ConsumptionAnalyticsResponse,
    ConsumptionTrendPoint,
    FacilityAnalyticsDetailResponse,
    FacilityStockSummary,
    MedicineAnalyticsDetailResponse,
    MedicineStockSummary,
    StockStatusDistribution,
    TopConsumedMedicine,
)
from app.models.common import PaginatedResponse, RiskLevel
from app.models.inventory import InventoryEnrichedItem
from app.repositories.consumption_repository import ConsumptionRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.services.expiry_service import parse_utc_date
from app.services.inventory_service import InventoryService

logger = logging.getLogger(__name__)


class InventoryAnalyticsService:
    """Computes network, facility, medicine, and consumption analytics from database records."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.consumption_repo = ConsumptionRepository(db)
        self.inventory_service = InventoryService(db)

    @staticmethod
    def _validate_date_range(start_date: Optional[date], end_date: Optional[date]) -> None:
        if start_date and end_date and start_date > end_date:
            raise ValidationDomainError("start_date cannot be after end_date.")

    def _build_all_enriched(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> tuple[list[InventoryEnrichedItem], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
        self._validate_date_range(start_date, end_date)
        if facility_id and not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if medicine_id and not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        facilities = self.facility_repo.list_all(limit=500)
        if allowed_facility_ids is not None:
            facilities = [f for f in facilities if f.get("id") in allowed_facility_ids]
        medicines = self.medicine_repo.list_all(limit=500)
        facilities_map = {f["id"]: f for f in facilities}
        medicines_map = {m["id"]: m for m in medicines}
        inv_docs = self.inventory_repo.list_all_matching(facility_id=facility_id, medicine_id=medicine_id)
        if allowed_facility_ids is not None:
            inv_docs = [d for d in inv_docs if d.get("facility_id") in allowed_facility_ids]

        enriched = self.inventory_service.enrich_inventory_records(
            inventory_docs=inv_docs,
            facilities_map=facilities_map,
            medicines_map=medicines_map,
            start_date=start_date,
            end_date=end_date,
        )
        return enriched, facilities_map, medicines_map

    @staticmethod
    def _summarize_facilities(
        enriched: list[InventoryEnrichedItem],
        facilities_map: dict[str, dict[str, Any]],
    ) -> list[FacilityStockSummary]:
        grouped: dict[str, list[InventoryEnrichedItem]] = {}
        for item in enriched:
            grouped.setdefault(item.facility_id, []).append(item)

        summaries: list[FacilityStockSummary] = []
        for fac_id, fac in facilities_map.items():
            items = grouped.get(fac_id, [])
            summaries.append(
                FacilityStockSummary(
                    facility_id=fac_id,
                    facility_code=fac["code"],
                    facility_name=fac["name"],
                    region=fac["region"],
                    facility_type=fac["type"],
                    total_medicines=len(items),
                    total_on_hand=sum(i.quantity_on_hand for i in items),
                    total_reserved=sum(i.quantity_reserved for i in items),
                    total_available=sum(i.available_quantity for i in items),
                    critical_count=sum(1 for i in items if i.stock_status == RiskLevel.CRITICAL),
                    high_risk_count=sum(1 for i in items if i.stock_status == RiskLevel.HIGH),
                    watch_count=sum(1 for i in items if i.stock_status == RiskLevel.WATCH),
                    healthy_count=sum(1 for i in items if i.stock_status == RiskLevel.HEALTHY),
                )
            )
        summaries.sort(key=lambda s: (s.critical_count, s.high_risk_count, s.facility_code), reverse=True)
        return summaries

    @staticmethod
    def _summarize_medicines(
        enriched: list[InventoryEnrichedItem],
        medicines_map: dict[str, dict[str, Any]],
    ) -> list[MedicineStockSummary]:
        grouped: dict[str, list[InventoryEnrichedItem]] = {}
        for item in enriched:
            grouped.setdefault(item.medicine_id, []).append(item)

        summaries: list[MedicineStockSummary] = []
        for med_id, med in medicines_map.items():
            items = grouped.get(med_id, [])
            if not items:
                continue
            total_avail = sum(i.available_quantity for i in items)
            total_burn = round(sum(i.avg_daily_consumption for i in items), 2)
            net_days = InventoryService.estimate_days_of_inventory_remaining(total_avail, total_burn)
            summaries.append(
                MedicineStockSummary(
                    medicine_id=med_id,
                    medicine_sku=med["sku"],
                    medicine_name=med["name"],
                    category=med["category"],
                    is_critical=bool(med["is_critical"]),
                    facilities_count=len(items),
                    total_on_hand=sum(i.quantity_on_hand for i in items),
                    total_reserved=sum(i.quantity_reserved for i in items),
                    total_available=total_avail,
                    avg_daily_consumption_network=total_burn,
                    estimated_network_days_remaining=net_days,
                    critical_facilities_count=sum(1 for i in items if i.stock_status == RiskLevel.CRITICAL),
                    attention_facilities_count=sum(
                        1 for i in items if i.stock_status in (RiskLevel.HIGH, RiskLevel.WATCH)
                    ),
                    healthy_facilities_count=sum(1 for i in items if i.stock_status == RiskLevel.HEALTHY),
                )
            )
        summaries.sort(key=lambda m: (m.critical_facilities_count, m.attention_facilities_count), reverse=True)
        return summaries

    def get_overview(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> AnalyticsOverviewResponse:
        enriched, facilities_map, medicines_map = self._build_all_enriched(
            start_date=start_date,
            end_date=end_date,
            allowed_facility_ids=allowed_facility_ids,
        )
        facility_summaries = self._summarize_facilities(enriched, facilities_map)
        medicine_summaries = self._summarize_medicines(enriched, medicines_map)

        status_dist = StockStatusDistribution(
            critical=sum(1 for i in enriched if i.stock_status == RiskLevel.CRITICAL),
            high=sum(1 for i in enriched if i.stock_status == RiskLevel.HIGH),
            watch=sum(1 for i in enriched if i.stock_status == RiskLevel.WATCH),
            healthy=sum(1 for i in enriched if i.stock_status == RiskLevel.HEALTHY),
        )

        # Medicine-level risk buckets (distinct medicines with >=1 critical, needing attention, or all healthy)
        meds_critical = sum(1 for m in medicine_summaries if m.critical_facilities_count > 0)
        meds_attention = sum(
            1
            for m in medicine_summaries
            if m.critical_facilities_count == 0 and m.attention_facilities_count > 0
        )
        meds_healthy = sum(
            1
            for m in medicine_summaries
            if m.critical_facilities_count == 0 and m.attention_facilities_count == 0
        )
        critical_facilities = [f for f in facility_summaries if f.critical_count > 0]

        thresholds = self.inventory_service.thresholds
        logger.info("Computed analytics overview for %d inventory records", len(enriched))
        return AnalyticsOverviewResponse(
            total_medicines_tracked=len(medicines_map),
            total_inventory_units=sum(i.quantity_on_hand for i in enriched),
            total_available_units=sum(i.available_quantity for i in enriched),
            total_reserved_units=sum(i.quantity_reserved for i in enriched),
            total_facilities=len(facilities_map),
            total_inventory_records=len(enriched),
            medicines_with_critical_stock=meds_critical,
            medicines_requiring_attention=meds_attention,
            medicines_with_healthy_stock=meds_healthy,
            status_distribution=status_dist,
            critical_facilities=critical_facilities,
            facility_summaries=facility_summaries,
            medicine_summaries=medicine_summaries,
            thresholds_days={
                "critical_below_days": thresholds.critical_days,
                "high_below_days": thresholds.high_days,
                "watch_below_days": thresholds.watch_days,
            },
        )

    def get_inventory_analytics(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        status: Optional[RiskLevel] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        page: int = 1,
        page_size: int = 50,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> PaginatedResponse[InventoryEnrichedItem]:
        enriched, _, _ = self._build_all_enriched(
            facility_id=facility_id,
            medicine_id=medicine_id,
            start_date=start_date,
            end_date=end_date,
            allowed_facility_ids=allowed_facility_ids,
        )
        if status is not None:
            enriched = [i for i in enriched if i.stock_status == status]

        risk_rank = {RiskLevel.CRITICAL: 0, RiskLevel.HIGH: 1, RiskLevel.WATCH: 2, RiskLevel.HEALTHY: 3}
        enriched.sort(key=lambda i: (risk_rank.get(i.stock_status, 9), i.days_of_inventory_remaining or 999999.0))

        total = len(enriched)
        start_idx = (page - 1) * page_size
        paged = enriched[start_idx : start_idx + page_size]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[InventoryEnrichedItem](
            items=paged,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_facility_analytics(
        self,
        facility_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
    ) -> FacilityAnalyticsDetailResponse:
        enriched, facilities_map, _ = self._build_all_enriched(
            facility_id=facility_id,
            start_date=start_date,
            end_date=end_date,
        )
        summaries = self._summarize_facilities(enriched, {facility_id: facilities_map[facility_id]})
        return FacilityAnalyticsDetailResponse(summary=summaries[0], items=enriched)

    def get_medicine_analytics(
        self,
        medicine_id: str,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> MedicineAnalyticsDetailResponse:
        enriched, _, medicines_map = self._build_all_enriched(
            medicine_id=medicine_id,
            start_date=start_date,
            end_date=end_date,
            allowed_facility_ids=allowed_facility_ids,
        )
        med = medicines_map[medicine_id]
        summaries = self._summarize_medicines(enriched, {medicine_id: med})
        summary = (
            summaries[0]
            if summaries
            else MedicineStockSummary(
                medicine_id=medicine_id,
                medicine_sku=med["sku"],
                medicine_name=med["name"],
                category=med["category"],
                is_critical=bool(med["is_critical"]),
                facilities_count=0,
                total_on_hand=0,
                total_reserved=0,
                total_available=0,
                avg_daily_consumption_network=0.0,
                estimated_network_days_remaining=None,
                critical_facilities_count=0,
                attention_facilities_count=0,
                healthy_facilities_count=0,
            )
        )
        return MedicineAnalyticsDetailResponse(summary=summary, facility_positions=enriched)

    def get_consumption_analytics(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        top_limit: int = 10,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> ConsumptionAnalyticsResponse:
        self._validate_date_range(start_date, end_date)
        if facility_id and not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if medicine_id and not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        effective_facility_ids: Optional[list[str]] = None
        if facility_id:
            effective_facility_ids = [facility_id]
        elif allowed_facility_ids is not None:
            effective_facility_ids = sorted(allowed_facility_ids)

        if effective_facility_ids is None or len(effective_facility_ids) == 1:
            scoped_fac = effective_facility_ids[0] if effective_facility_ids else None
            raw_trends = self.consumption_repo.get_daily_trends(
                start_date=start_date,
                end_date=end_date,
                facility_id=scoped_fac,
                medicine_id=medicine_id,
            )
            raw_top = self.consumption_repo.get_top_medicines_consumption(
                start_date=start_date,
                end_date=end_date,
                facility_id=scoped_fac,
                limit=top_limit,
            )
        else:
            trend_by_date: dict[str, dict[str, Any]] = {}
            top_by_med: dict[str, float] = {}
            for fid in effective_facility_ids:
                for row in self.consumption_repo.get_daily_trends(
                    start_date=start_date,
                    end_date=end_date,
                    facility_id=fid,
                    medicine_id=medicine_id,
                ):
                    d_key = str(row["date"])
                    bucket = trend_by_date.setdefault(d_key, {"date": d_key, "total_units_consumed": 0.0, "records_count": 0})
                    bucket["total_units_consumed"] += float(row["total_units_consumed"])
                    bucket["records_count"] += int(row["records_count"])
                for row in self.consumption_repo.get_top_medicines_consumption(
                    start_date=start_date,
                    end_date=end_date,
                    facility_id=fid,
                    limit=500,
                ):
                    mid = str(row["medicine_id"])
                    top_by_med[mid] = top_by_med.get(mid, 0.0) + float(row["total_units_consumed"])
            raw_trends = [trend_by_date[k] for k in sorted(trend_by_date.keys())]
            raw_top = [
                {"medicine_id": mid, "total_units_consumed": round(total, 2)}
                for mid, total in sorted(top_by_med.items(), key=lambda kv: kv[1], reverse=True)[:top_limit]
            ]

        trends = [
            ConsumptionTrendPoint(
                date=parse_utc_date(t["date"]),
                total_units_consumed=round(float(t["total_units_consumed"]), 2),
                records_count=t["records_count"],
            )
            for t in raw_trends
        ]

        medicines_map = {m["id"]: m for m in self.medicine_repo.list_all(limit=500)}
        num_days = max(1, len(trends))
        top_medicines: list[TopConsumedMedicine] = []
        for row in raw_top:
            med = medicines_map.get(row["medicine_id"])
            if not med:
                continue
            top_medicines.append(
                TopConsumedMedicine(
                    medicine_id=row["medicine_id"],
                    medicine_sku=med["sku"],
                    medicine_name=med["name"],
                    category=med["category"],
                    total_units_consumed=row["total_units_consumed"],
                    avg_daily_consumption=round(row["total_units_consumed"] / num_days, 2),
                )
            )

        total_consumed = round(sum(t.total_units_consumed for t in trends), 2)
        avg_daily_network = round(total_consumed / len(trends), 2) if trends else 0.0

        return ConsumptionAnalyticsResponse(
            start_date=start_date,
            end_date=end_date,
            total_units_consumed=total_consumed,
            average_daily_network_consumption=avg_daily_network,
            trends=trends,
            top_medicines=top_medicines,
        )
