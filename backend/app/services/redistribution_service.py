"""Smart resource redistribution orchestration service using Google OR-Tools."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import logging
import math
import threading
from typing import Any, Optional
import uuid
from pymongo.database import Database

from app.core.auth import AuthenticatedPrincipal, UserRole, assert_facility_access
from app.core.exceptions import AuthorizationError, NotFoundError
from app.core.transactions import run_in_transaction
from app.models.common import AuditAction, PaginatedResponse, TransferStatus
from app.models.redistribution import (
    MedicineOptimizationSummaryItem,
    RedistributionOptimizeRequest,
    RedistributionOptimizeResponse,
    RedistributionSummaryResponse,
    TransferProposalCreate,
    TransferProposalResponse,
)
from app.optimization.config import OptimizationConfig
from app.optimization.input_builder import build_medicine_problems
from app.optimization.redistributor import RedistributionOptimizer
from app.repositories.facility_repository import FacilityRepository
from app.repositories.idempotency_repository import IdempotencyRepository, hash_request_payload
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.prediction_repository import PredictionRepository
from app.repositories.procurement_repository import ProcurementRepository
from app.repositories.transfer_repository import TransferRepository
from app.services.audit_service import AuditService
from app.services.expiry_service import ExpiryIntelligenceService
from app.services.inventory_service import InventoryService
from app.services.surplus_service import SurplusDetectionService

logger = logging.getLogger(__name__)
_OPT_IDEMPOTENCY_LOCK = threading.Lock()


class RedistributionService:
    """Orchestrates donor/recipient discovery, OR-Tools optimization, and persistence."""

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
        self.surplus_service = SurplusDetectionService(db, reference_date=self.reference_date)

    def optimize_redistribution(
        self,
        request: Optional[RedistributionOptimizeRequest] = None,
        actor: str = "system",
        actor_role: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> RedistributionOptimizeResponse:
        req = request or RedistributionOptimizeRequest()
        entity_scope = req.medicine_id or "network"
        request_hash = hash_request_payload(req.model_dump(mode="json"))
        idem_hash = (
            hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:16]
            if idempotency_key
            else None
        )
        if idempotency_key:
            cached = self.idempotency_repo.check_existing(
                operation="redistribution_optimize",
                idempotency_key=idempotency_key,
                entity_id=entity_scope,
                request_hash=request_hash,
            )
            if cached is not None:
                return RedistributionOptimizeResponse(**cached)

        if req.medicine_id and not self.medicine_repo.get_by_id(req.medicine_id):
            raise NotFoundError(f"Medicine '{req.medicine_id}' not found")

        config = OptimizationConfig(
            planning_horizon_days=req.planning_horizon_days,
            recipient_coverage_days=req.recipient_coverage_days,
            min_remaining_shelf_life_days=req.min_remaining_shelf_life_days,
            max_distance_km=req.max_distance_km,
        )
        optimizer = RedistributionOptimizer(config)

        facilities_map = {f["id"]: f for f in self.facility_repo.list_all(limit=500)}
        medicines_map = {m["id"]: m for m in self.medicine_repo.list_all(limit=500)}
        inv_docs = self.inventory_repo.list_all_matching(medicine_id=req.medicine_id)
        enriched_inventory = self.inventory_service.enrich_inventory_records(
            inv_docs, facilities_map, medicines_map
        )

        surplus_page = self.surplus_service.list_facility_surplus(
            medicine_id=req.medicine_id,
            planning_horizon_days=req.planning_horizon_days,
            only_surplus=False,
            page=1,
            page_size=2000,
        )
        batches_page = self.expiry_service.list_batches(
            medicine_id=req.medicine_id,
            include_expired=False,
            page=1,
            page_size=5000,
        )

        # Latest predictions indexed by (facility_id, medicine_id) -> {horizon: doc}
        pred_docs, _ = self.prediction_repo.list_predictions(
            medicine_id=req.medicine_id,
            only_latest=True,
            page=1,
            page_size=5000,
        )
        predictions_by_pair: dict[tuple[str, str], dict[int, dict[str, Any]]] = {}
        for p in pred_docs:
            pair = (p["facility_id"], p["medicine_id"])
            predictions_by_pair.setdefault(pair, {})[int(p["forecast_horizon_days"])] = p

        # Eligible incoming PO quantities
        incoming_orders = self.procurement_repo.get_incoming_stock_map(
            reference_date=self.reference_date.isoformat()
        )
        incoming_po_qty_map: dict[tuple[str, str], int] = {}
        for pair, orders in incoming_orders.items():
            incoming_po_qty_map[pair] = sum(
                int(o.get("approved_qty") if o.get("approved_qty") is not None else o.get("recommended_qty", 0))
                for o in orders
            )

        problems = build_medicine_problems(
            surplus_items=surplus_page.items,
            enriched_inventory=enriched_inventory,
            batches=batches_page.items,
            facilities_map=facilities_map,
            medicines_map=medicines_map,
            predictions_by_pair=predictions_by_pair,
            incoming_po_qty_map=incoming_po_qty_map,
            config=config,
            medicine_id_filter=req.medicine_id,
        )

        run_suffix = uuid.uuid4().hex[:8]
        run_id = f"OPT-{self.reference_date.isoformat()}-{run_suffix}"
        now_utc = datetime.now(timezone.utc)
        expires_at = now_utc + timedelta(hours=48)
        inv_by_pair = {(d["facility_id"], d["medicine_id"]): d for d in inv_docs}
        solver_summary: list[MedicineOptimizationSummaryItem] = []
        pending_models: list[dict[str, Any]] = []
        total_unmet = 0
        total_expiry_saved = 0.0

        for problem in problems:
            result = optimizer.solve_medicine(
                problem,
                require_full_satisfaction=req.require_full_satisfaction,
            )
            total_unmet += result.total_unmet_demand

            for prop in result.proposals:
                raw_code = (
                    f"TRF-{self.reference_date.isoformat()}-{prop['source_facility_code']}-"
                    f"{prop['target_facility_code']}-{prop['medicine_sku']}-{prop['batch_number']}"
                )
                proposal_code = (
                    f"{raw_code[:87]}-{run_suffix}" if idempotency_key else raw_code[:96]
                )
                src_inv = inv_by_pair.get((prop["source_facility_id"], prop["medicine_id"]), {})
                model = TransferProposalCreate(
                    proposal_code=proposal_code[:96],
                    run_id=run_id,
                    run_date=self.reference_date,
                    source_facility_id=prop["source_facility_id"],
                    source_facility_code=prop["source_facility_code"],
                    source_facility_name=prop["source_facility_name"],
                    target_facility_id=prop["target_facility_id"],
                    target_facility_code=prop["target_facility_code"],
                    target_facility_name=prop["target_facility_name"],
                    medicine_id=prop["medicine_id"],
                    medicine_sku=prop["medicine_sku"],
                    medicine_name=prop["medicine_name"],
                    batch_id=prop["batch_id"],
                    batch_number=prop["batch_number"],
                    quantity=prop["quantity"],
                    transport_mode=prop["transport_mode"],
                    distance_km=prop["distance_km"],
                    estimated_transit_hours=prop["estimated_transit_hours"],
                    transport_cost=prop["transport_cost"],
                    expiry_risk_saved=prop["expiry_risk_saved"],
                    optimization_score=prop["optimization_score"],
                    solver_status=prop["solver_status"],
                    constraint_validation_status=prop["constraint_validation_status"],
                    status=TransferStatus.PENDING,
                    human_approved=False,
                    transfer_executed=False,
                    rationale=prop["rationale"],
                    explanation_details=prop["explanation_details"],
                    idempotency_key=idem_hash,
                    actor_id=actor,
                    actor_role=actor_role,
                    expires_at=expires_at,
                    source_inventory_snapshot={
                        "quantity_on_hand": src_inv.get("quantity_on_hand"),
                        "quantity_reserved": src_inv.get("quantity_reserved"),
                        "safety_stock": src_inv.get("safety_stock"),
                        "batch_id": prop["batch_id"],
                        "captured_at": now_utc.isoformat(),
                    },
                )
                pending_models.append(model.model_dump())
                total_expiry_saved = round(total_expiry_saved + prop["expiry_risk_saved"], 2)

            solver_summary.append(
                MedicineOptimizationSummaryItem(
                    medicine_id=result.medicine_id,
                    medicine_sku=result.medicine_sku,
                    medicine_name=result.medicine_name,
                    solver_status=result.solver_status,
                    objective_score=result.objective_score,
                    constraints_valid=result.constraints_valid,
                    constraint_violations=result.constraint_violations,
                    total_units_proposed=result.total_units_proposed,
                    total_demand_evaluated=result.total_demand_evaluated,
                    total_unmet_demand=result.total_unmet_demand,
                    recommendations_count=len(result.proposals),
                    limitations=result.limitations,
                )
            )

        def _persist(session: Any) -> RedistributionOptimizeResponse:
            if idempotency_key:
                cached_tx = self.idempotency_repo.check_existing(
                    operation="redistribution_optimize",
                    idempotency_key=idempotency_key,
                    entity_id=entity_scope,
                    request_hash=request_hash,
                    session=session,
                )
                if cached_tx is not None:
                    return RedistributionOptimizeResponse(**cached_tx)

            persisted_recommendations: list[TransferProposalResponse] = []
            for item_payload in pending_models:
                saved = self.transfer_repo.upsert_proposal(item_payload, session=session)
                persisted_recommendations.append(TransferProposalResponse(**saved))

            total_units_recommended = sum(r.quantity for r in persisted_recommendations)
            response = RedistributionOptimizeResponse(
                run_id=run_id,
                run_date=self.reference_date,
                medicines_evaluated=len(problems),
                recommendations_created=len(persisted_recommendations),
                total_units_recommended=total_units_recommended,
                total_unmet_demand=total_unmet,
                total_expiry_risk_saved=total_expiry_saved,
                objective_weights=config.to_weights_dict(),
                solver_summary=solver_summary,
                recommendations=persisted_recommendations,
            )
            if idempotency_key:
                self.idempotency_repo.save_completed(
                    operation="redistribution_optimize",
                    idempotency_key=idempotency_key,
                    entity_id=entity_scope,
                    request_hash=request_hash,
                    response_payload=response.model_dump(mode="json"),
                    session=session,
                )
            self.audit_service.record_action(
                actor=actor,
                action=AuditAction.TRANSFER_PROPOSED,
                entity_type="redistribution_run",
                entity_id=run_id,
                after_state={
                    "medicines_evaluated": len(problems),
                    "recommendations_created": len(persisted_recommendations),
                    "total_units_recommended": total_units_recommended,
                    "total_unmet_demand": total_unmet,
                },
                metadata={
                    "objective_weights": config.to_weights_dict(),
                    "actor_role": actor_role,
                    "idempotency_key_hash": idem_hash,
                },
                session=session,
            )
            return response

        if idempotency_key:
            with _OPT_IDEMPOTENCY_LOCK:
                cached_locked = self.idempotency_repo.check_existing(
                    operation="redistribution_optimize",
                    idempotency_key=idempotency_key,
                    entity_id=entity_scope,
                    request_hash=request_hash,
                )
                if cached_locked is not None:
                    return RedistributionOptimizeResponse(**cached_locked)
                response = run_in_transaction(self.db, _persist)
        else:
            response = run_in_transaction(self.db, _persist)
        logger.info(
            "Optimization run %s completed: %d medicines evaluated, %d recommendations (%d units)",
            response.run_id,
            response.medicines_evaluated,
            response.recommendations_created,
            response.total_units_recommended,
        )
        return response

    @staticmethod
    def _resolve_allowed_facilities(
        principal: Optional[AuthenticatedPrincipal],
        facility_id: Optional[str] = None,
        action_label: str = "view redistribution recommendations",
    ) -> Optional[list[str]]:
        if principal is None or principal.role == UserRole.ADMIN:
            return None
        if facility_id:
            assert_facility_access(principal, [facility_id], action_label)
        if not principal.allowed_facility_ids:
            raise AuthorizationError(
                f"Principal '{principal.actor_id}' ({principal.role.value}) is not assigned to any authorized facility."
            )
        return list(principal.allowed_facility_ids)

    def list_recommendations(
        self,
        status: Optional[TransferStatus] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        run_id: Optional[str] = None,
        principal: Optional[AuthenticatedPrincipal] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> PaginatedResponse[TransferProposalResponse]:
        allowed_facilities = self._resolve_allowed_facilities(principal, facility_id=facility_id)
        if facility_id and not self.facility_repo.get_by_id(facility_id):
            raise NotFoundError(f"Facility '{facility_id}' not found")
        if medicine_id and not self.medicine_repo.get_by_id(medicine_id):
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        docs, total = self.transfer_repo.list_proposals(
            status=status.value if status else None,
            facility_id=facility_id,
            medicine_id=medicine_id,
            run_id=run_id,
            allowed_facility_ids=allowed_facilities,
            page=page,
            page_size=page_size,
        )
        items = [TransferProposalResponse(**d) for d in docs]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[TransferProposalResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_recommendation(
        self,
        recommendation_id: str,
        principal: Optional[AuthenticatedPrincipal] = None,
    ) -> TransferProposalResponse:
        doc = self.transfer_repo.get_by_id(recommendation_id)
        if not doc:
            raise NotFoundError(f"Redistribution recommendation '{recommendation_id}' not found")
        if principal is not None:
            assert_facility_access(
                principal,
                [doc["source_facility_id"], doc["target_facility_id"]],
                "view redistribution recommendation",
            )
        return TransferProposalResponse(**doc)

    def get_summary(
        self,
        principal: Optional[AuthenticatedPrincipal] = None,
    ) -> RedistributionSummaryResponse:
        allowed_facilities = self._resolve_allowed_facilities(principal)
        docs, _ = self.transfer_repo.list_proposals(
            allowed_facility_ids=allowed_facilities,
            page=1,
            page_size=1000,
        )
        items = [TransferProposalResponse(**d) for d in docs]
        pending = [i for i in items if i.status == TransferStatus.PENDING]
        return RedistributionSummaryResponse(
            total_recommendations=len(items),
            pending_count=len(pending),
            approved_count=sum(1 for i in items if i.status == TransferStatus.APPROVED),
            in_transit_count=sum(1 for i in items if i.status == TransferStatus.IN_TRANSIT),
            rejected_count=sum(1 for i in items if i.status == TransferStatus.REJECTED),
            cancelled_count=sum(1 for i in items if i.status == TransferStatus.CANCELLED),
            completed_count=sum(1 for i in items if i.status == TransferStatus.COMPLETED),
            total_pending_units=sum(i.quantity for i in pending),
            total_transport_cost=round(sum(i.transport_cost for i in items), 2),
            total_expiry_risk_saved=round(sum(i.expiry_risk_saved for i in items), 2),
            top_recommendations=items[:10],
        )
