"""Medicine expiry intelligence and FEFO prioritization service."""

from collections import defaultdict
from datetime import date, datetime, timezone
import logging
import math
from typing import Any, Optional
from pymongo.database import Database

from app.core.config import get_settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.models.common import PaginatedResponse
from app.models.expiry import (
    ExpiryBatchAnalysisItem,
    ExpiryByEntitySummary,
    ExpiryOverviewResponse,
    ExpiryStatus,
    ExpiryTrendPoint,
    ExpiryWindowSummary,
)
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.medicine_repository import MedicineRepository

logger = logging.getLogger(__name__)


def parse_utc_date(raw_value: Any) -> date:
    """Parse date, datetime, or ISO string consistently into a UTC calendar date."""
    if isinstance(raw_value, datetime):
        if raw_value.tzinfo is not None:
            return raw_value.astimezone(timezone.utc).date()
        return raw_value.date()
    if isinstance(raw_value, date):
        return raw_value
    if isinstance(raw_value, str):
        return date.fromisoformat(raw_value[:10])
    raise ValidationDomainError(f"Unsupported date format: {raw_value!r}")


class ExpiryIntelligenceService:
    """Analyzes batch shelf life, FEFO ordering, and expiry exposure without double counting."""

    def __init__(
        self,
        db: Database,
        reference_date: Optional[date] = None,
    ) -> None:
        self.db = db
        settings = get_settings()
        self.critical_days = settings.expiry_critical_days
        self.warning_days = settings.expiry_warning_days
        self.upcoming_days = settings.expiry_upcoming_days
        self.reference_date = reference_date or datetime.now(timezone.utc).date()
        self.expiry_repo = ExpiryRepository(db)
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)

    def classify_expiry_status(self, days_until_expiry: int) -> ExpiryStatus:
        """Map remaining shelf life in days to a deterministic ExpiryStatus."""
        if days_until_expiry < 0:
            return ExpiryStatus.EXPIRED
        if days_until_expiry <= self.critical_days:
            return ExpiryStatus.CRITICAL
        if days_until_expiry <= self.warning_days:
            return ExpiryStatus.WARNING
        if days_until_expiry <= self.upcoming_days:
            return ExpiryStatus.UPCOMING
        return ExpiryStatus.HEALTHY

    @staticmethod
    def recommend_batch_action(status: ExpiryStatus, available_qty: int, is_quarantined: bool) -> str:
        """Generate a safe, compliant inventory recommendation (never transfer expired stock)."""
        if status == ExpiryStatus.EXPIRED:
            return "QUARANTINE_AND_DISPOSE_DO_NOT_TRANSFER"
        if is_quarantined:
            return "HOLD_QUARANTINED_DO_NOT_TRANSFER"
        if available_qty == 0:
            return "NO_AVAILABLE_UNITS_RESERVED_OR_DEPLETED"
        if status == ExpiryStatus.CRITICAL:
            return "URGENT_FEFO_DISPENSE_OR_LOCAL_REDISTRIBUTION"
        if status == ExpiryStatus.WARNING:
            return "PRIORITIZE_FEFO_CONSUMPTION_OR_REDISTRIBUTE_SURPLUS"
        if status == ExpiryStatus.UPCOMING:
            return "MONITOR_AND_ALLOCATE_FEFO"
        return "NORMAL_FEFO_ROTATION"

    def _analyze_batches(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        max_expiry_date: Optional[date] = None,
        min_expiry_date: Optional[date] = None,
    ) -> list[ExpiryBatchAnalysisItem]:
        if facility_id and not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if medicine_id and not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")
        if min_expiry_date and max_expiry_date and min_expiry_date > max_expiry_date:
            raise ValidationDomainError("start_date cannot be after end_date.")

        batches = self.expiry_repo.list_all_fefo(
            facility_id=facility_id,
            medicine_id=medicine_id,
            max_expiry_date=max_expiry_date,
            min_expiry_date=min_expiry_date,
        )
        facilities_map = {f["id"]: f for f in self.facility_repo.list_all(limit=500)}
        medicines_map = {m["id"]: m for m in self.medicine_repo.list_all(limit=500)}

        analyzed: list[ExpiryBatchAnalysisItem] = []
        seen_batch_ids: set[str] = set()

        for batch in batches:
            batch_id = batch["id"]
            if batch_id in seen_batch_ids:
                continue
            seen_batch_ids.add(batch_id)

            fac = facilities_map.get(batch["facility_id"])
            med = medicines_map.get(batch["medicine_id"])
            if not fac or not med:
                continue

            qty_on_hand = max(0, int(batch.get("quantity", 0)))
            reserved_qty = max(0, min(qty_on_hand, int(batch.get("reserved_quantity", 0))))
            available_qty = max(0, qty_on_hand - reserved_qty)

            exp_date = parse_utc_date(batch["expiry_date"])
            days_until_expiry = (exp_date - self.reference_date).days
            exp_status = self.classify_expiry_status(days_until_expiry)
            is_quarantined = str(batch.get("status", "")).lower() == "quarantined"

            # Expired or quarantined or zero-available batches are never transferable
            is_transferable = (
                exp_status != ExpiryStatus.EXPIRED
                and not is_quarantined
                and available_qty > 0
            )
            unit_cost = float(batch.get("unit_cost", med["unit_cost"]))
            at_risk_value = round(available_qty * unit_cost, 2)

            analyzed.append(
                ExpiryBatchAnalysisItem(
                    batch_id=batch_id,
                    batch_number=batch["batch_number"],
                    facility_id=batch["facility_id"],
                    facility_name=fac["name"],
                    medicine_id=batch["medicine_id"],
                    medicine_name=med["name"],
                    medicine_sku=med["sku"],
                    quantity_on_hand=qty_on_hand,
                    reserved_quantity=reserved_qty,
                    available_quantity=available_qty,
                    expiry_date=exp_date,
                    days_until_expiry=days_until_expiry,
                    expiry_status=exp_status,
                    unit_cost=unit_cost,
                    at_risk_value=at_risk_value,
                    is_transferable=is_transferable,
                    recommended_action=self.recommend_batch_action(
                        exp_status, available_qty, is_quarantined
                    ),
                    is_simulated=bool(batch.get("is_simulated", True)),
                    data_label=str(
                        batch.get("data_label")
                        or ("SIMULATED" if batch.get("is_simulated", True) else "OPERATIONAL")
                    ),
                )
            )

        # Strict FEFO order: earliest expiry date first, tie-broken by batch_number
        analyzed.sort(key=lambda b: (b.expiry_date, b.batch_number))
        return analyzed

    def list_batches(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        expiry_status: Optional[ExpiryStatus] = None,
        within_days: Optional[int] = None,
        include_expired: bool = True,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        page: int = 1,
        page_size: int = 50,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> PaginatedResponse[ExpiryBatchAnalysisItem]:
        """Return paginated FEFO-ordered expiry batch analysis."""
        items = self._analyze_batches(
            facility_id=facility_id,
            medicine_id=medicine_id,
            min_expiry_date=start_date,
            max_expiry_date=end_date,
        )
        if allowed_facility_ids is not None:
            items = [b for b in items if b.facility_id in allowed_facility_ids]
        if not include_expired:
            items = [b for b in items if b.expiry_status != ExpiryStatus.EXPIRED]
        if expiry_status is not None:
            items = [b for b in items if b.expiry_status == expiry_status]
        if within_days is not None:
            items = [b for b in items if 0 <= b.days_until_expiry <= within_days]

        total = len(items)
        start_idx = (page - 1) * page_size
        paged = items[start_idx : start_idx + page_size]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[ExpiryBatchAnalysisItem](
            items=paged,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_critical_batches(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> PaginatedResponse[ExpiryBatchAnalysisItem]:
        """Return expired and critically expiring (<= 7 days) batches ordered by FEFO."""
        items = self._analyze_batches(facility_id=facility_id, medicine_id=medicine_id)
        if allowed_facility_ids is not None:
            items = [b for b in items if b.facility_id in allowed_facility_ids]
        critical = [
            b
            for b in items
            if b.expiry_status in (ExpiryStatus.EXPIRED, ExpiryStatus.CRITICAL)
        ]
        total = len(critical)
        start_idx = (page - 1) * page_size
        paged = critical[start_idx : start_idx + page_size]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[ExpiryBatchAnalysisItem](
            items=paged,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_expiry_overview(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> ExpiryOverviewResponse:
        """Compute network or filtered expiry buckets, distributions, and trends."""
        items = self._analyze_batches(facility_id=facility_id, medicine_id=medicine_id)
        if allowed_facility_ids is not None:
            items = [b for b in items if b.facility_id in allowed_facility_ids]

        def window_summary(label: str, max_days: int) -> ExpiryWindowSummary:
            matched = [b for b in items if 0 <= b.days_until_expiry <= max_days]
            return ExpiryWindowSummary(
                window_label=label,
                batch_count=len(matched),
                available_units=sum(b.available_quantity for b in matched),
                estimated_value=round(sum(b.at_risk_value for b in matched), 2),
            )

        expired = [b for b in items if b.expiry_status == ExpiryStatus.EXPIRED]
        status_dist: dict[str, int] = {s.value: 0 for s in ExpiryStatus}
        med_agg: dict[str, dict[str, Any]] = {}
        fac_agg: dict[str, dict[str, Any]] = {}
        month_agg: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"batch_count": 0, "available_units": 0, "estimated_value": 0.0}
        )

        for b in items:
            status_dist[b.expiry_status.value] += 1

            # Medicine aggregation
            m_entry = med_agg.setdefault(
                b.medicine_id,
                {
                    "entity_id": b.medicine_id,
                    "entity_name": b.medicine_name,
                    "expired_units": 0,
                    "expiring_30d_units": 0,
                    "expiring_90d_units": 0,
                    "at_risk_value_30d": 0.0,
                    "batch_count": 0,
                },
            )
            m_entry["batch_count"] += 1
            if b.days_until_expiry < 0:
                m_entry["expired_units"] += b.available_quantity
            elif b.days_until_expiry <= 30:
                m_entry["expiring_30d_units"] += b.available_quantity
                m_entry["expiring_90d_units"] += b.available_quantity
                m_entry["at_risk_value_30d"] = round(m_entry["at_risk_value_30d"] + b.at_risk_value, 2)
            elif b.days_until_expiry <= 90:
                m_entry["expiring_90d_units"] += b.available_quantity

            # Facility aggregation
            f_entry = fac_agg.setdefault(
                b.facility_id,
                {
                    "entity_id": b.facility_id,
                    "entity_name": b.facility_name,
                    "expired_units": 0,
                    "expiring_30d_units": 0,
                    "expiring_90d_units": 0,
                    "at_risk_value_30d": 0.0,
                    "batch_count": 0,
                },
            )
            f_entry["batch_count"] += 1
            if b.days_until_expiry < 0:
                f_entry["expired_units"] += b.available_quantity
            elif b.days_until_expiry <= 30:
                f_entry["expiring_30d_units"] += b.available_quantity
                f_entry["expiring_90d_units"] += b.available_quantity
                f_entry["at_risk_value_30d"] = round(f_entry["at_risk_value_30d"] + b.at_risk_value, 2)
            elif b.days_until_expiry <= 90:
                f_entry["expiring_90d_units"] += b.available_quantity

            month_key = b.expiry_date.strftime("%Y-%m")
            month_agg[month_key]["batch_count"] += 1
            month_agg[month_key]["available_units"] += b.available_quantity
            month_agg[month_key]["estimated_value"] = round(
                month_agg[month_key]["estimated_value"] + b.at_risk_value, 2
            )

        by_medicine = sorted(
            [ExpiryByEntitySummary(**v) for v in med_agg.values()],
            key=lambda x: (x.expired_units + x.expiring_30d_units, x.expiring_90d_units),
            reverse=True,
        )
        by_facility = sorted(
            [ExpiryByEntitySummary(**v) for v in fac_agg.values()],
            key=lambda x: (x.expired_units + x.expiring_30d_units, x.expiring_90d_units),
            reverse=True,
        )
        trends = [
            ExpiryTrendPoint(month=m, **vals) for m, vals in sorted(month_agg.items(), key=lambda kv: kv[0])
        ]

        logger.info("Computed expiry overview across %d batches", len(items))
        return ExpiryOverviewResponse(
            reference_date=self.reference_date,
            total_batches_analyzed=len(items),
            total_available_units=sum(b.available_quantity for b in items),
            expired_batches_count=len(expired),
            expired_units=sum(b.available_quantity for b in expired),
            expired_value=round(sum(b.at_risk_value for b in expired), 2),
            expiring_within_7_days=window_summary("0-7 days", 7),
            expiring_within_15_days=window_summary("0-15 days", 15),
            expiring_within_30_days=window_summary("0-30 days", 30),
            expiring_within_60_days=window_summary("0-60 days", 60),
            expiring_within_90_days=window_summary("0-90 days", 90),
            status_distribution=status_dist,
            expiring_by_medicine=by_medicine,
            expiring_by_facility=by_facility,
            expiry_trends=trends,
        )

    def get_usable_batch_summary_map(self) -> dict[tuple[str, str], dict[str, int]]:
        """Aggregate non-expired, non-quarantined, and expired available units per (facility, medicine)."""
        items = self._analyze_batches()
        summary: dict[tuple[str, str], dict[str, int]] = {}
        for b in items:
            bucket = summary.setdefault(
                (b.facility_id, b.medicine_id),
                {"usable_units": 0, "expired_units": 0, "near_expiry_usable_units": 0, "has_batches": 1},
            )
            if b.expiry_status == ExpiryStatus.EXPIRED:
                bucket["expired_units"] += b.available_quantity
            elif b.is_transferable:
                bucket["usable_units"] += b.available_quantity
                if b.days_until_expiry <= self.warning_days:
                    bucket["near_expiry_usable_units"] += b.available_quantity
        return summary
