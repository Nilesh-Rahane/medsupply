"""Procurement approval, purchase-order placement, receipt, and cancellation service."""

from datetime import date, datetime, timedelta, timezone
import logging
from typing import Any, Optional
import uuid
from pymongo.database import Database

from app.core.auth import AuthenticatedPrincipal, assert_facility_access
from app.core.exceptions import ConflictError, NotFoundError, ValidationDomainError
from app.core.transactions import run_in_transaction
from app.models.common import AuditAction, BatchStatus, ProcurementStatus
from app.models.expiry import ExpiryBatchCreate
from app.models.procurement import (
    ProcurementApproveRequest,
    ProcurementCancelRequest,
    ProcurementOrderResponse,
    ProcurementPlaceOrderRequest,
    ProcurementReceiveRequest,
    ProcurementRejectRequest,
)
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.idempotency_repository import IdempotencyRepository, hash_request_payload
from app.repositories.inventory_movement_repository import InventoryMovementRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.procurement_repository import ProcurementRepository
from app.services.audit_service import AuditService

logger = logging.getLogger(__name__)

ALLOWED_PROCUREMENT_TRANSITIONS: dict[str, set[str]] = {
    ProcurementStatus.PENDING.value: {ProcurementStatus.APPROVED.value, ProcurementStatus.REJECTED.value},
    ProcurementStatus.RECOMMENDED.value: {ProcurementStatus.APPROVED.value, ProcurementStatus.REJECTED.value},
    ProcurementStatus.APPROVED.value: {ProcurementStatus.ORDERED.value, ProcurementStatus.CANCELLED.value},
    ProcurementStatus.ORDERED.value: {ProcurementStatus.RECEIVED.value, ProcurementStatus.CANCELLED.value},
    ProcurementStatus.REJECTED.value: set(),
    ProcurementStatus.RECEIVED.value: set(),
    ProcurementStatus.CANCELLED.value: set(),
}


class ProcurementWorkflowService:
    """Enforces procurement lifecycle transitions, idempotency, capacity checks, and atomic receipt."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.procurement_repo = ProcurementRepository(db)
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.expiry_repo = ExpiryRepository(db)
        self.movement_repo = InventoryMovementRepository(db)
        self.idempotency_repo = IdempotencyRepository(db)
        self.audit_service = AuditService(db)

    @staticmethod
    def _assert_transition(current_status: str, target_status: str) -> None:
        allowed = ALLOWED_PROCUREMENT_TRANSITIONS.get(current_status, set())
        if target_status not in allowed:
            raise ConflictError(
                f"Invalid procurement state transition: '{current_status}' -> '{target_status}'.",
                code="INVALID_STATE_TRANSITION",
            )

    def approve_recommendation(
        self,
        recommendation_id: str,
        request: ProcurementApproveRequest,
        principal: AuthenticatedPrincipal,
    ) -> ProcurementOrderResponse:
        doc = self.procurement_repo.get_by_id(recommendation_id)
        if not doc:
            raise NotFoundError(f"Procurement recommendation '{recommendation_id}' not found")

        assert_facility_access(principal, [doc["facility_id"]], "approve procurement")
        self._assert_transition(doc["status"], ProcurementStatus.APPROVED.value)

        approved_qty = request.approved_qty or int(doc["recommended_qty"])
        now = datetime.now(timezone.utc)
        history = list(doc.get("workflow_history", []))
        history.append(
            {
                "from": doc["status"],
                "to": ProcurementStatus.APPROVED.value,
                "actor_id": principal.actor_id,
                "actor_role": principal.role.value,
                "timestamp": now.isoformat(),
                "approved_qty": approved_qty,
                "notes": request.approval_notes,
            }
        )
        updated = self.procurement_repo.update_with_version(
            entity_id=recommendation_id,
            expected_version=int(doc.get("version", 1)),
            extra_filter={"status": doc["status"]},
            updates={
                "status": ProcurementStatus.APPROVED.value,
                "previous_status": doc["status"],
                "approved_qty": approved_qty,
                "total_cost": round(approved_qty * float(doc["unit_cost"]), 2),
                "approved_by": principal.actor_id,
                "approved_at": now,
                "approval_notes": request.approval_notes,
                "workflow_history": history,
            },
        )
        if not updated:
            raise ConflictError("Procurement record changed concurrently.", code="VERSION_CONFLICT")

        self.audit_service.record_workflow_event(
            entity_type="procurement",
            entity_id=recommendation_id,
            action=AuditAction.PO_APPROVED,
            previous_status=doc["status"],
            new_status=ProcurementStatus.APPROVED.value,
            actor_id=principal.actor_id,
            actor_role=principal.role.value,
            reason=request.approval_notes,
            details={"approved_qty": approved_qty},
        )
        return ProcurementOrderResponse(**updated)

    def reject_recommendation(
        self,
        recommendation_id: str,
        request: ProcurementRejectRequest,
        principal: AuthenticatedPrincipal,
    ) -> ProcurementOrderResponse:
        reason = request.reason.strip()
        if not reason:
            raise ValidationDomainError("Rejection reason must not be empty.")
        doc = self.procurement_repo.get_by_id(recommendation_id)
        if not doc:
            raise NotFoundError(f"Procurement recommendation '{recommendation_id}' not found")

        assert_facility_access(principal, [doc["facility_id"]], "reject procurement")
        self._assert_transition(doc["status"], ProcurementStatus.REJECTED.value)

        now = datetime.now(timezone.utc)
        history = list(doc.get("workflow_history", []))
        history.append(
            {
                "from": doc["status"],
                "to": ProcurementStatus.REJECTED.value,
                "actor_id": principal.actor_id,
                "actor_role": principal.role.value,
                "timestamp": now.isoformat(),
                "reason": reason,
            }
        )
        updated = self.procurement_repo.update_with_version(
            entity_id=recommendation_id,
            expected_version=int(doc.get("version", 1)),
            extra_filter={"status": doc["status"]},
            updates={
                "status": ProcurementStatus.REJECTED.value,
                "previous_status": doc["status"],
                "rejected_by": principal.actor_id,
                "rejected_at": now,
                "rejection_reason": reason,
                "workflow_history": history,
            },
        )
        if not updated:
            raise ConflictError("Procurement record changed concurrently.", code="VERSION_CONFLICT")

        self.audit_service.record_workflow_event(
            entity_type="procurement",
            entity_id=recommendation_id,
            action=AuditAction.PO_REJECTED,
            previous_status=doc["status"],
            new_status=ProcurementStatus.REJECTED.value,
            actor_id=principal.actor_id,
            actor_role=principal.role.value,
            reason=reason,
        )
        return ProcurementOrderResponse(**updated)

    def place_order(
        self,
        recommendation_id: str,
        request: ProcurementPlaceOrderRequest,
        principal: AuthenticatedPrincipal,
    ) -> ProcurementOrderResponse:
        req_hash = hash_request_payload(
            {
                "recommendation_id": recommendation_id,
                "ordered_qty": request.ordered_qty,
                "supplier_name": request.supplier_name,
                "expected_delivery_date": request.expected_delivery_date,
            }
        )
        cached = self.idempotency_repo.check_existing(
            operation="procurement_place_order",
            idempotency_key=request.idempotency_key,
            entity_id=recommendation_id,
            request_hash=req_hash,
        )
        if cached is not None:
            return ProcurementOrderResponse(**cached)

        def _tx(session: Optional[Any]) -> dict[str, Any]:
            cached_in_tx = self.idempotency_repo.check_existing(
                operation="procurement_place_order",
                idempotency_key=request.idempotency_key,
                entity_id=recommendation_id,
                request_hash=req_hash,
                session=session,
            )
            if cached_in_tx is not None:
                return cached_in_tx

            doc = self.procurement_repo.get_by_id(recommendation_id, session=session)
            if not doc:
                raise NotFoundError(f"Procurement recommendation '{recommendation_id}' not found")

            assert_facility_access(principal, [doc["facility_id"]], "place procurement order")
            self._assert_transition(doc["status"], ProcurementStatus.ORDERED.value)

            ordered_qty = request.ordered_qty or int(doc.get("approved_qty") or doc["recommended_qty"])
            now = datetime.now(timezone.utc)
            today = now.date()
            po_ref = f"PO-ORD-{today.isoformat()}-{uuid.uuid4().hex[:8].upper()}"
            eta = request.expected_delivery_date or (today + timedelta(days=int(doc["lead_time_days"])))

            history = list(doc.get("workflow_history", []))
            history.append(
                {
                    "from": ProcurementStatus.APPROVED.value,
                    "to": ProcurementStatus.ORDERED.value,
                    "actor_id": principal.actor_id,
                    "actor_role": principal.role.value,
                    "timestamp": now.isoformat(),
                    "purchase_order_reference": po_ref,
                    "ordered_qty": ordered_qty,
                    "supplier_name": request.supplier_name,
                }
            )
            updated = self.procurement_repo.update_with_version(
                entity_id=recommendation_id,
                expected_version=int(doc.get("version", 1)),
                extra_filter={"status": ProcurementStatus.APPROVED.value},
                updates={
                    "status": ProcurementStatus.ORDERED.value,
                    "previous_status": ProcurementStatus.APPROVED.value,
                    "purchase_order_reference": po_ref,
                    "supplier_name": request.supplier_name,
                    "ordered_qty": ordered_qty,
                    "total_cost": round(ordered_qty * float(doc["unit_cost"]), 2),
                    "expected_delivery_date": eta,
                    "ordered_by": principal.actor_id,
                    "ordered_at": now,
                    "workflow_history": history,
                },
                session=session,
            )
            if not updated:
                raise ConflictError("Procurement record changed concurrently.", code="VERSION_CONFLICT")

            self.audit_service.record_workflow_event(
                entity_type="procurement",
                entity_id=recommendation_id,
                action=AuditAction.PO_ORDERED,
                previous_status=ProcurementStatus.APPROVED.value,
                new_status=ProcurementStatus.ORDERED.value,
                actor_id=principal.actor_id,
                actor_role=principal.role.value,
                reason=request.order_notes,
                idempotency_key=request.idempotency_key,
                details={
                    "purchase_order_reference": po_ref,
                    "ordered_qty": ordered_qty,
                    "supplier_name": request.supplier_name,
                },
                session=session,
            )
            self.idempotency_repo.save_completed(
                operation="procurement_place_order",
                idempotency_key=request.idempotency_key,
                entity_id=recommendation_id,
                request_hash=req_hash,
                response_payload=updated,
                session=session,
            )
            return updated

        result = run_in_transaction(self.db, _tx)
        return ProcurementOrderResponse(**result)

    def receive_order(
        self,
        recommendation_id: str,
        request: ProcurementReceiveRequest,
        principal: AuthenticatedPrincipal,
    ) -> ProcurementOrderResponse:
        req_hash = hash_request_payload(
            {
                "recommendation_id": recommendation_id,
                "actual_received_quantity": request.actual_received_quantity,
                "batch_number": request.batch_number,
                "expiry_date": request.expiry_date,
                "discrepancy_reason": request.discrepancy_reason,
                "allow_over_receipt_exception": request.allow_over_receipt_exception,
            }
        )
        cached = self.idempotency_repo.check_existing(
            operation="procurement_receive",
            idempotency_key=request.idempotency_key,
            entity_id=recommendation_id,
            request_hash=req_hash,
        )
        if cached is not None:
            return ProcurementOrderResponse(**cached)

        def _tx(session: Optional[Any]) -> dict[str, Any]:
            cached_in_tx = self.idempotency_repo.check_existing(
                operation="procurement_receive",
                idempotency_key=request.idempotency_key,
                entity_id=recommendation_id,
                request_hash=req_hash,
                session=session,
            )
            if cached_in_tx is not None:
                return cached_in_tx

            doc = self.procurement_repo.get_by_id(recommendation_id, session=session)
            if not doc:
                raise NotFoundError(f"Procurement order '{recommendation_id}' not found")

            assert_facility_access(principal, [doc["facility_id"]], "receive procurement order")
            self._assert_transition(doc["status"], ProcurementStatus.RECEIVED.value)

            ordered_qty = int(doc.get("ordered_qty") or doc.get("approved_qty") or doc["recommended_qty"])
            received_qty = int(request.actual_received_quantity)

            if received_qty > ordered_qty:
                if not request.allow_over_receipt_exception or not (request.discrepancy_reason or "").strip():
                    raise ValidationDomainError(
                        f"Actual received quantity ({received_qty}) cannot exceed ordered quantity ({ordered_qty}) without explicit exception and discrepancy reason."
                    )
            if received_qty < ordered_qty and not (request.discrepancy_reason or "").strip():
                raise ValidationDomainError(
                    "discrepancy_reason is required for partial procurement receipt."
                )

            inv = self.inventory_repo.find_one(
                {"facility_id": doc["facility_id"], "medicine_id": doc["medicine_id"]},
                session=session,
            )
            med = self.medicine_repo.get_by_id(doc["medicine_id"], session=session)
            if not inv or not med:
                raise NotFoundError("Target inventory or medicine record not found.")

            on_hand = int(inv["quantity_on_hand"])
            reserved = int(inv.get("quantity_reserved", 0))
            max_cap = int(inv["max_capacity"])
            if on_hand + received_qty > max_cap:
                raise ValidationDomainError(
                    f"Procurement receipt exceeds facility capacity: current={on_hand}, received={received_qty}, max_capacity={max_cap}."
                )

            now = datetime.now(timezone.utc)
            today = now.date()
            mfg_date = request.manufacture_date or today
            exp_date = request.expiry_date or (today + timedelta(days=int(med["shelf_life_days"])))
            batch_number = request.batch_number or f"BATCH-PO-{today.isoformat()}-{uuid.uuid4().hex[:6].upper()}"

            # Validate new batch strictly (must be unexpired and valid mfg < exp)
            batch_model = ExpiryBatchCreate(
                batch_number=batch_number,
                facility_id=doc["facility_id"],
                medicine_id=doc["medicine_id"],
                inventory_id=inv["id"],
                quantity=received_qty,
                reserved_quantity=0,
                manufacture_date=mfg_date,
                expiry_date=exp_date,
                unit_cost=float(doc["unit_cost"]),
                status=BatchStatus.NEAR_EXPIRY if (exp_date - today).days <= 30 else BatchStatus.ACTIVE,
                validate_not_expired=True,
            )
            saved_batch = self.expiry_repo.upsert_batch(batch_model.model_dump(), session=session)

            new_on_hand = on_hand + received_qty
            upd_inv = self.inventory_repo.update_quantities(
                inventory_id=inv["id"],
                quantity_on_hand=new_on_hand,
                quantity_reserved=reserved,
                expected_version=int(inv.get("version", 1)),
                session=session,
            )
            if not upd_inv:
                raise ConflictError("Inventory modified concurrently during receipt.", code="VERSION_CONFLICT")

            po_ref = doc.get("purchase_order_reference") or doc["po_number"]
            self.movement_repo.record_movement(
                {
                    "facility_id": doc["facility_id"],
                    "medicine_id": doc["medicine_id"],
                    "batch_id": saved_batch["id"],
                    "batch_number": batch_number,
                    "movement_type": "PROCUREMENT_RECEIPT",
                    "quantity_delta": received_qty,
                    "before_on_hand": on_hand,
                    "after_on_hand": new_on_hand,
                    "entity_type": "procurement",
                    "entity_id": recommendation_id,
                    "execution_reference": po_ref,
                    "actor_id": principal.actor_id,
                },
                session=session,
            )

            history = list(doc.get("workflow_history", []))
            history.append(
                {
                    "from": ProcurementStatus.ORDERED.value,
                    "to": ProcurementStatus.RECEIVED.value,
                    "actor_id": principal.actor_id,
                    "actor_role": principal.role.value,
                    "timestamp": now.isoformat(),
                    "actual_received_quantity": received_qty,
                    "batch_number": batch_number,
                    "discrepancy_reason": request.discrepancy_reason,
                }
            )
            updated = self.procurement_repo.update_with_version(
                entity_id=recommendation_id,
                expected_version=int(doc.get("version", 1)),
                extra_filter={"status": ProcurementStatus.ORDERED.value},
                updates={
                    "status": ProcurementStatus.RECEIVED.value,
                    "previous_status": ProcurementStatus.ORDERED.value,
                    "actual_received_quantity": received_qty,
                    "received_by": principal.actor_id,
                    "received_at": now,
                    "discrepancy_reason": request.discrepancy_reason,
                    "workflow_history": history,
                },
                session=session,
            )
            if not updated:
                raise ConflictError("Procurement record changed concurrently.", code="VERSION_CONFLICT")

            self.audit_service.record_workflow_event(
                entity_type="procurement",
                entity_id=recommendation_id,
                action=AuditAction.PO_RECEIVED,
                previous_status=ProcurementStatus.ORDERED.value,
                new_status=ProcurementStatus.RECEIVED.value,
                actor_id=principal.actor_id,
                actor_role=principal.role.value,
                reason=request.discrepancy_reason or request.receipt_notes,
                idempotency_key=request.idempotency_key,
                details={
                    "purchase_order_reference": po_ref,
                    "ordered_qty": ordered_qty,
                    "actual_received_quantity": received_qty,
                    "batch_number": batch_number,
                },
                session=session,
            )
            self.idempotency_repo.save_completed(
                operation="procurement_receive",
                idempotency_key=request.idempotency_key,
                entity_id=recommendation_id,
                request_hash=req_hash,
                response_payload=updated,
                session=session,
            )
            return updated

        result = run_in_transaction(self.db, _tx)
        return ProcurementOrderResponse(**result)

    def cancel_order(
        self,
        recommendation_id: str,
        request: ProcurementCancelRequest,
        principal: AuthenticatedPrincipal,
    ) -> ProcurementOrderResponse:
        reason = request.reason.strip()
        if not reason:
            raise ValidationDomainError("Cancellation reason must not be empty.")
        doc = self.procurement_repo.get_by_id(recommendation_id)
        if not doc:
            raise NotFoundError(f"Procurement order '{recommendation_id}' not found")

        assert_facility_access(principal, [doc["facility_id"]], "cancel procurement order")
        self._assert_transition(doc["status"], ProcurementStatus.CANCELLED.value)

        now = datetime.now(timezone.utc)
        history = list(doc.get("workflow_history", []))
        history.append(
            {
                "from": doc["status"],
                "to": ProcurementStatus.CANCELLED.value,
                "actor_id": principal.actor_id,
                "actor_role": principal.role.value,
                "timestamp": now.isoformat(),
                "reason": reason,
            }
        )
        updated = self.procurement_repo.update_with_version(
            entity_id=recommendation_id,
            expected_version=int(doc.get("version", 1)),
            extra_filter={"status": doc["status"]},
            updates={
                "status": ProcurementStatus.CANCELLED.value,
                "previous_status": doc["status"],
                "cancelled_by": principal.actor_id,
                "cancelled_at": now,
                "cancellation_reason": reason,
                "workflow_history": history,
            },
        )
        if not updated:
            raise ConflictError("Procurement record changed concurrently.", code="VERSION_CONFLICT")

        self.audit_service.record_workflow_event(
            entity_type="procurement",
            entity_id=recommendation_id,
            action=AuditAction.PO_CANCELLED,
            previous_status=doc["status"],
            new_status=ProcurementStatus.CANCELLED.value,
            actor_id=principal.actor_id,
            actor_role=principal.role.value,
            reason=reason,
        )
        return ProcurementOrderResponse(**updated)
