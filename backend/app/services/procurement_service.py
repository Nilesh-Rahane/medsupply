"""Intelligent procurement planning service."""

from datetime import date, datetime, timedelta, timezone
import logging
import math
from typing import Any, Optional
import uuid
from pymongo.database import Database

from app.core.exceptions import NotFoundError
from app.core.transactions import run_in_transaction
from app.models.common import AuditAction, PaginatedResponse, ProcurementStatus
from app.models.procurement import (
    ProcurementOrderCreate,
    ProcurementOrderResponse,
    ProcurementPlanRequest,
    ProcurementPlanResponse,
    ProcurementSummaryResponse,
)
from app.repositories.facility_repository import FacilityRepository
from app.repositories.idempotency_repository import IdempotencyRepository, hash_request_payload
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.prediction_repository import PredictionRepository
from app.repositories.procurement_repository import ProcurementRepository
from app.repositories.transfer_repository import TransferRepository
from app.services.audit_service import AuditService
from app.services.expiry_service import ExpiryIntelligenceService, parse_utc_date
from app.services.inventory_service import InventoryService

logger = logging.getLogger(__name__)


class ProcurementService:
    """
    Determines net procurement needs accounting for forecasts, safety stock,
    replenishment lead time, usable non-expired inventory, and relevant incoming supply.

    Urgency thresholds (days_remaining = usable_available_stock / predicted_daily_demand):
    - IMMEDIATE: usable_available_stock <= safety_stock or days_remaining < lead_time_days
    - URGENT: lead_time_days <= days_remaining < lead_time_days + 3
    - PLANNED: days_remaining >= lead_time_days + 3 (or zero demand with deficit)
    """

    URGENT_BUFFER_DAYS: int = 3

    def __init__(
        self,
        db: Database,
        reference_date: Optional[date] = None,
    ) -> None:
        self.db = db
        self.reference_date = reference_date or datetime.now(timezone.utc).date()
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.prediction_repo = PredictionRepository(db)
        self.procurement_repo = ProcurementRepository(db)
        self.transfer_repo = TransferRepository(db)
        self.idempotency_repo = IdempotencyRepository(db)
        self.audit_service = AuditService(db)
        self.inventory_service = InventoryService(db)
        self.expiry_service = ExpiryIntelligenceService(db, reference_date=self.reference_date)

    @staticmethod
    def _select_prediction(preds: dict[int, dict[str, Any]], coverage_window_days: int) -> Optional[dict[str, Any]]:
        """Choose forecast matching the coverage window with clean fallbacks."""
        if not preds:
            return None
        if coverage_window_days <= 7:
            return preds.get(7) or preds.get(14) or preds.get(30)
        if coverage_window_days <= 14:
            return preds.get(14) or preds.get(30) or preds.get(7)
        return preds.get(30) or preds.get(14) or preds.get(7)

    def generate_plan(
        self,
        request: Optional[ProcurementPlanRequest] = None,
        actor: str = "system",
        actor_role: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> ProcurementPlanResponse:
        req = request or ProcurementPlanRequest()
        entity_scope = req.facility_id or "network"
        request_hash = hash_request_payload(req.model_dump(mode="json"))
        if idempotency_key:
            cached = self.idempotency_repo.check_existing(
                operation="procurement_plan",
                idempotency_key=idempotency_key,
                entity_id=entity_scope,
                request_hash=request_hash,
            )
            if cached is not None:
                return ProcurementPlanResponse(**cached)

        if req.facility_id and not self.facility_repo.get_by_id(req.facility_id):
            raise NotFoundError(f"Facility '{req.facility_id}' not found")
        if req.medicine_id and not self.medicine_repo.get_by_id(req.medicine_id):
            raise NotFoundError(f"Medicine '{req.medicine_id}' not found")

        facilities_map = {f["id"]: f for f in self.facility_repo.list_all(limit=500)}
        medicines_map = {m["id"]: m for m in self.medicine_repo.list_all(limit=500)}
        inv_docs = self.inventory_repo.list_all_matching(
            facility_id=req.facility_id,
            medicine_id=req.medicine_id,
        )
        enriched = self.inventory_service.enrich_inventory_records(
            inv_docs, facilities_map, medicines_map
        )
        batch_summary_map = self.expiry_service.get_usable_batch_summary_map()

        pred_docs, _ = self.prediction_repo.list_predictions(
            facility_id=req.facility_id,
            medicine_id=req.medicine_id,
            only_latest=True,
            page=1,
            page_size=5000,
        )
        preds_by_pair: dict[tuple[str, str], dict[int, dict[str, Any]]] = {}
        for p in pred_docs:
            preds_by_pair.setdefault((p["facility_id"], p["medicine_id"]), {})[int(p["forecast_horizon_days"])] = p

        # Incoming POs (only ordered & approved; never double-count recommended POs)
        incoming_po_map = self.procurement_repo.get_incoming_stock_map(
            reference_date=self.reference_date.isoformat()
        )
        incoming_transfer_map = (
            self.transfer_repo.get_approved_incoming_transfer_map()
            if req.include_approved_transfers
            else {}
        )

        run_id = f"PROC-{self.reference_date.isoformat()}-{uuid.uuid4().hex[:8]}"
        pending_orders: list[dict[str, Any]] = []

        for inv in enriched:
            fac = facilities_map.get(inv.facility_id)
            med = medicines_map.get(inv.medicine_id)
            if not fac or not med:
                continue

            pair = (inv.facility_id, inv.medicine_id)

            # Exclude BOTH reserved units and expired/quarantined batches from usable available stock
            batch_info = batch_summary_map.get(pair)
            if batch_info is not None:
                usable_available = min(inv.available_quantity, batch_info["usable_units"])
                expired_excluded = batch_info["expired_units"]
            else:
                usable_available = inv.available_quantity
                expired_excluded = 0

            coverage_window_days = inv.lead_time_days + req.planning_horizon_days
            preds = preds_by_pair.get(pair, {})
            primary_pred = self._select_prediction(preds, coverage_window_days)

            if primary_pred:
                predicted_daily = max(0.0, float(primary_pred["predicted_daily_demand"]))
                demand_source = f"ml_prediction ({primary_pred.get('model_name', 'model')}, {primary_pred.get('forecast_horizon_days')}d)"
                risk_without = str(primary_pred.get("risk_level", inv.stock_status.value))
            else:
                predicted_daily = max(0.0, float(inv.avg_daily_consumption))
                demand_source = "historical_average_fallback"
                risk_without = inv.stock_status.value

            # Only include incoming POs whose expected_delivery_date falls within [reference_date, reference_date + coverage_window_days]
            horizon_cutoff = self.reference_date + timedelta(days=coverage_window_days)
            pair_pos = incoming_po_map.get(pair, [])
            relevant_po_list: list[tuple[date, int]] = []
            excluded_late_po_qty = 0
            for o in pair_pos:
                qty = max(
                    0,
                    int(o.get("approved_qty") if o.get("approved_qty") is not None else o.get("recommended_qty", 0)),
                )
                eta = parse_utc_date(o["expected_delivery_date"])
                if self.reference_date <= eta <= horizon_cutoff:
                    relevant_po_list.append((eta, qty))
                elif eta > horizon_cutoff:
                    excluded_late_po_qty += qty

            incoming_po_qty = sum(q for _, q in relevant_po_list)
            incoming_transfer_qty = incoming_transfer_map.get(pair, 0)
            total_incoming = incoming_po_qty + incoming_transfer_qty

            # Target stock covers lead-time + planning-horizon demand plus single safety_stock buffer
            expected_demand_horizon = round(predicted_daily * coverage_window_days, 2)
            target_stock_level = round(inv.safety_stock + expected_demand_horizon, 2)
            net_position = usable_available + total_incoming
            raw_deficit = target_stock_level - net_position

            if raw_deficit <= 0:
                continue

            receiving_capacity = max(0, inv.max_capacity - inv.quantity_on_hand)
            if receiving_capacity <= 0:
                continue

            recommended_qty = min(math.ceil(raw_deficit), receiving_capacity)
            if recommended_qty <= 0:
                continue

            days_rem = (
                round(usable_available / predicted_daily, 2)
                if predicted_daily > 0
                else None
            )
            if usable_available <= inv.safety_stock or (days_rem is not None and days_rem < inv.lead_time_days):
                urgency = "IMMEDIATE"
                order_offset = 0
            elif days_rem is not None and days_rem < inv.lead_time_days + self.URGENT_BUFFER_DAYS:
                urgency = "URGENT"
                order_offset = 1
            else:
                urgency = "PLANNED"
                order_offset = max(0, int((days_rem or (inv.lead_time_days + 5)) - inv.lead_time_days - 2))

            recommended_order_date = self.reference_date + timedelta(days=order_offset)
            expected_delivery_date = recommended_order_date + timedelta(days=inv.lead_time_days)
            days_until_delivery = order_offset + inv.lead_time_days

            # Demand during lead time from today until order delivery
            demand_during_lead = round(predicted_daily * days_until_delivery, 2)
            incoming_by_delivery = sum(q for eta, q in relevant_po_list if eta <= expected_delivery_date) + incoming_transfer_qty

            # Two distinct, mathematically consistent checkpoints:
            # 1) On delivery (after lead time): usable_available + incoming_by_delivery + recommended_qty - demand_during_lead
            # 2) At end of full coverage horizon (lead_time + planning_horizon): usable_available + total_incoming + recommended_qty - expected_demand_horizon
            expected_stock_on_delivery = round(
                usable_available + incoming_by_delivery + recommended_qty - demand_during_lead,
                2,
            )
            expected_stock_at_horizon_end = round(
                usable_available + total_incoming + recommended_qty - expected_demand_horizon,
                2,
            )

            unit_cost = float(med["unit_cost"])
            total_cost = round(recommended_qty * unit_cost, 2)

            explanation = (
                f"Recommend ordering {recommended_qty} {med['unit']} of {med['name']} for {fac['name']} "
                f"({urgency}, order by {recommended_order_date.isoformat()}). "
                f"Usable available ({usable_available}) + relevant incoming ({total_incoming}) falls short of "
                f"{coverage_window_days}-day target ({target_stock_level:.1f}: safety {inv.safety_stock} + "
                f"{coverage_window_days}d demand {expected_demand_horizon:.1f} via {demand_source}). "
                f"Projected stock upon delivery (day {days_until_delivery}, after {demand_during_lead:.1f} lead-time demand): "
                f"{expected_stock_on_delivery:.1f} {med['unit']}; projected end-of-horizon stock (day {coverage_window_days}): "
                f"{expected_stock_at_horizon_end:.1f} {med['unit']}."
            )

            po_number = f"PO-PLAN-{self.reference_date.isoformat()}-{fac['code']}-{med['sku']}"
            model = ProcurementOrderCreate(
                po_number=po_number[:96],
                run_id=run_id,
                run_date=self.reference_date,
                facility_id=inv.facility_id,
                facility_code=fac["code"],
                facility_name=fac["name"],
                medicine_id=inv.medicine_id,
                medicine_sku=med["sku"],
                medicine_name=med["name"],
                unit=med["unit"],
                recommended_qty=recommended_qty,
                approved_qty=None,
                unit_cost=unit_cost,
                total_cost=total_cost,
                lead_time_days=inv.lead_time_days,
                expected_delivery_date=expected_delivery_date,
                recommended_order_date=recommended_order_date,
                urgency=urgency,
                risk_without_procurement=risk_without,
                demand_during_lead_time=demand_during_lead,
                expected_stock_on_delivery=expected_stock_on_delivery,
                expected_stock_after_procurement=expected_stock_at_horizon_end,
                explanation=explanation,
                calculation_breakdown={
                    "quantity_on_hand": inv.quantity_on_hand,
                    "reserved_stock_excluded": inv.quantity_reserved,
                    "expired_stock_excluded": expired_excluded,
                    "available_stock": usable_available,
                    "safety_stock": inv.safety_stock,
                    "predicted_daily_demand": predicted_daily,
                    "demand_source": demand_source,
                    "lead_time_days": inv.lead_time_days,
                    "order_offset_days": order_offset,
                    "days_until_delivery": days_until_delivery,
                    "planning_horizon_days": req.planning_horizon_days,
                    "coverage_window_days": coverage_window_days,
                    "demand_during_lead_time": demand_during_lead,
                    "expected_demand_over_horizon": expected_demand_horizon,
                    "incoming_purchase_orders": incoming_po_qty,
                    "excluded_late_incoming_pos": excluded_late_po_qty,
                    "incoming_approved_transfers": incoming_transfer_qty,
                    "target_stock_level": target_stock_level,
                    "raw_net_deficit": round(raw_deficit, 2),
                    "receiving_capacity_cap": receiving_capacity,
                    "expected_stock_on_delivery": expected_stock_on_delivery,
                    "expected_stock_at_horizon_end": expected_stock_at_horizon_end,
                },
                status=ProcurementStatus.RECOMMENDED,
            )
            pending_orders.append(model.model_dump())

        urgency_rank = {"IMMEDIATE": 0, "URGENT": 1, "PLANNED": 2}
        pending_orders.sort(key=lambda r: (urgency_rank.get(str(r.get("urgency", "")), 9), -float(r.get("total_cost", 0.0))))

        immediate_cnt = sum(1 for r in pending_orders if r.get("urgency") == "IMMEDIATE")
        urgent_cnt = sum(1 for r in pending_orders if r.get("urgency") == "URGENT")
        planned_cnt = sum(1 for r in pending_orders if r.get("urgency") == "PLANNED")
        total_units = sum(int(r.get("recommended_qty", 0)) for r in pending_orders)
        total_cost = round(sum(float(r.get("total_cost", 0.0)) for r in pending_orders), 2)

        def _persist(session: Any) -> ProcurementPlanResponse:
            saved_recommendations: list[ProcurementOrderResponse] = []
            for order_payload in pending_orders:
                saved = self.procurement_repo.upsert_order(order_payload, session=session)
                saved_recommendations.append(ProcurementOrderResponse(**saved))

            self.audit_service.record_action(
                actor=actor,
                action=AuditAction.PO_RECOMMENDED,
                entity_type="procurement_plan",
                entity_id=run_id,
                after_state={
                    "pairs_evaluated": len(enriched),
                    "recommendations_count": len(saved_recommendations),
                    "immediate_count": immediate_cnt,
                    "total_recommended_units": total_units,
                    "total_estimated_cost": total_cost,
                },
                metadata={"actor_role": actor_role} if actor_role else None,
                session=session,
            )
            response_obj = ProcurementPlanResponse(
                run_id=run_id,
                run_date=self.reference_date,
                planning_horizon_days=req.planning_horizon_days,
                pairs_evaluated=len(enriched),
                recommendations_count=len(saved_recommendations),
                immediate_count=immediate_cnt,
                urgent_count=urgent_cnt,
                planned_count=planned_cnt,
                total_recommended_units=total_units,
                total_estimated_cost=total_cost,
                recommendations=saved_recommendations,
            )
            if idempotency_key:
                self.idempotency_repo.save_completed(
                    operation="procurement_plan",
                    idempotency_key=idempotency_key,
                    entity_id=entity_scope,
                    request_hash=request_hash,
                    response_payload=response_obj.model_dump(mode="json"),
                    session=session,
                )
            return response_obj

        response_obj = run_in_transaction(self.db, _persist)
        logger.info(
            "Procurement plan %s generated %d recommendations (%d units, $%.2f)",
            run_id,
            response_obj.recommendations_count,
            total_units,
            total_cost,
        )
        return response_obj

    def list_recommendations(
        self,
        status: Optional[ProcurementStatus] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        urgency: Optional[str] = None,
        run_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> PaginatedResponse[ProcurementOrderResponse]:
        if facility_id and not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if medicine_id and not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        if allowed_facility_ids is not None:
            all_docs, _ = self.procurement_repo.list_orders(
                status=status.value if status else None,
                facility_id=facility_id,
                medicine_id=medicine_id,
                urgency=urgency,
                run_id=run_id,
                page=1,
                page_size=2000,
            )
            filtered = [d for d in all_docs if d.get("facility_id") in allowed_facility_ids]
            total = len(filtered)
            start_idx = (page - 1) * page_size
            docs = filtered[start_idx : start_idx + page_size]
        else:
            docs, total = self.procurement_repo.list_orders(
                status=status.value if status else None,
                facility_id=facility_id,
                medicine_id=medicine_id,
                urgency=urgency,
                run_id=run_id,
                page=page,
                page_size=page_size,
            )
        items = [ProcurementOrderResponse(**d) for d in docs]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[ProcurementOrderResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_recommendation(self, recommendation_id: str) -> ProcurementOrderResponse:
        doc = self.procurement_repo.get_by_id(recommendation_id)
        if not doc:
            raise NotFoundError(f"Procurement recommendation '{recommendation_id}' not found")
        return ProcurementOrderResponse(**doc)

    def get_summary(self, allowed_facility_ids: Optional[set[str]] = None) -> ProcurementSummaryResponse:
        docs, _ = self.procurement_repo.list_orders(page=1, page_size=1000)
        if allowed_facility_ids is not None:
            docs = [d for d in docs if d.get("facility_id") in allowed_facility_ids]
        items = [ProcurementOrderResponse(**d) for d in docs]
        rec_only = [i for i in items if i.status in (ProcurementStatus.PENDING, ProcurementStatus.RECOMMENDED)]
        return ProcurementSummaryResponse(
            total_recommendations=len(items),
            recommended_status_count=len(rec_only),
            ordered_or_approved_count=sum(
                1 for i in items if i.status in (ProcurementStatus.ORDERED, ProcurementStatus.APPROVED)
            ),
            received_count=sum(1 for i in items if i.status == ProcurementStatus.RECEIVED),
            rejected_count=sum(1 for i in items if i.status == ProcurementStatus.REJECTED),
            cancelled_count=sum(1 for i in items if i.status == ProcurementStatus.CANCELLED),
            immediate_count=sum(1 for i in items if i.urgency == "IMMEDIATE"),
            urgent_count=sum(1 for i in items if i.urgency == "URGENT"),
            planned_count=sum(1 for i in items if i.urgency == "PLANNED"),
            total_recommended_units=sum(i.recommended_qty for i in rec_only),
            total_estimated_cost=round(sum(i.total_cost for i in rec_only), 2),
            top_recommendations=items[:10],
        )
