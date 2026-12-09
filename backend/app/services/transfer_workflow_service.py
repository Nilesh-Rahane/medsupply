"""Secure transfer approval, dispatch, completion, and partial-delivery reconciliation service."""

from datetime import datetime, timezone
import logging
from typing import Any, Optional
import uuid
from pymongo.database import Database

from app.core.auth import AuthenticatedPrincipal, UserRole, assert_facility_access
from app.core.exceptions import AuthorizationError, ConflictError, NotFoundError, ValidationDomainError
from app.core.transactions import run_in_transaction
from app.models.common import AuditAction, BatchStatus, TransferStatus
from app.models.redistribution import (
    TransferApproveRequest,
    TransferCancelRequest,
    TransferCompleteRequest,
    TransferDispatchRequest,
    TransferExecutionResponse,
    TransferProposalResponse,
    TransferRejectRequest,
)
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.idempotency_repository import IdempotencyRepository, hash_request_payload
from app.repositories.inventory_movement_repository import InventoryMovementRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.repositories.transfer_execution_repository import TransferExecutionRepository
from app.repositories.transfer_repository import TransferRepository
from app.services.audit_service import AuditService
from app.services.expiry_service import parse_utc_date
from app.services.inventory_service import InventoryService

logger = logging.getLogger(__name__)

ALLOWED_TRANSFER_TRANSITIONS: dict[str, set[str]] = {
    TransferStatus.PENDING.value: {TransferStatus.APPROVED.value, TransferStatus.REJECTED.value},
    TransferStatus.APPROVED.value: {TransferStatus.IN_TRANSIT.value, TransferStatus.CANCELLED.value},
    TransferStatus.IN_TRANSIT.value: {TransferStatus.COMPLETED.value},
    TransferStatus.REJECTED.value: set(),
    TransferStatus.CANCELLED.value: set(),
    TransferStatus.COMPLETED.value: set(),
}


class TransferWorkflowService:
    """Enforces transfer lifecycle state machine, safety checks, idempotency, and atomic execution."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.transfer_repo = TransferRepository(db)
        self.execution_repo = TransferExecutionRepository(db)
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.expiry_repo = ExpiryRepository(db)
        self.movement_repo = InventoryMovementRepository(db)
        self.idempotency_repo = IdempotencyRepository(db)
        self.audit_service = AuditService(db)

    @staticmethod
    def _assert_transition(current_status: str, target_status: str) -> None:
        allowed = ALLOWED_TRANSFER_TRANSITIONS.get(current_status, set())
        if target_status not in allowed:
            raise ConflictError(
                f"Invalid transfer state transition: '{current_status}' -> '{target_status}'.",
                code="INVALID_STATE_TRANSITION",
            )

    @staticmethod
    def _assert_review_facility_access(principal: AuthenticatedPrincipal, transfer: dict[str, Any], action: str) -> None:
        if principal.role == UserRole.ADMIN:
            return
        src = transfer["source_facility_id"]
        tgt = transfer["target_facility_id"]
        if not (principal.can_access_facility(src) or principal.can_access_facility(tgt)):
            raise AuthorizationError(
                f"Principal '{principal.actor_id}' is not authorized to {action} transfers outside their permitted facilities."
            )

    def approve_transfer(
        self,
        transfer_id: str,
        request: TransferApproveRequest,
        principal: AuthenticatedPrincipal,
    ) -> TransferProposalResponse:
        doc = self.transfer_repo.get_by_id(transfer_id)
        if not doc:
            raise NotFoundError(f"Transfer recommendation '{transfer_id}' not found")
        self._assert_review_facility_access(principal, doc, "approve")
        self._assert_transition(doc["status"], TransferStatus.APPROVED.value)

        now = datetime.now(timezone.utc)
        history = list(doc.get("workflow_history", []))
        history.append(
            {
                "from": doc["status"],
                "to": TransferStatus.APPROVED.value,
                "actor_id": principal.actor_id,
                "actor_role": principal.role.value,
                "timestamp": now.isoformat(),
                "notes": request.approval_notes,
            }
        )
        updated = self.transfer_repo.update_with_version(
            entity_id=transfer_id,
            expected_version=int(doc.get("version", 1)),
            extra_filter={"status": doc["status"]},
            updates={
                "status": TransferStatus.APPROVED.value,
                "previous_status": doc["status"],
                "human_approved": True,
                "approved_by": principal.actor_id,
                "approved_at": now,
                "approval_notes": request.approval_notes,
                "reviewed_by": principal.actor_id,
                "reviewed_at": now,
                "workflow_history": history,
            },
        )
        if not updated:
            raise ConflictError("Transfer state changed concurrently; retry after refreshing.", code="VERSION_CONFLICT")

        self.audit_service.record_workflow_event(
            entity_type="transfer",
            entity_id=transfer_id,
            action=AuditAction.TRANSFER_APPROVED,
            previous_status=doc["status"],
            new_status=TransferStatus.APPROVED.value,
            actor_id=principal.actor_id,
            actor_role=principal.role.value,
            reason=request.approval_notes,
        )
        return TransferProposalResponse(**updated)

    def reject_transfer(
        self,
        transfer_id: str,
        request: TransferRejectRequest,
        principal: AuthenticatedPrincipal,
    ) -> TransferProposalResponse:
        reason = request.reason.strip()
        if not reason:
            raise ValidationDomainError("Rejection reason must not be empty.")
        doc = self.transfer_repo.get_by_id(transfer_id)
        if not doc:
            raise NotFoundError(f"Transfer recommendation '{transfer_id}' not found")
        self._assert_review_facility_access(principal, doc, "reject")
        self._assert_transition(doc["status"], TransferStatus.REJECTED.value)

        now = datetime.now(timezone.utc)
        history = list(doc.get("workflow_history", []))
        history.append(
            {
                "from": doc["status"],
                "to": TransferStatus.REJECTED.value,
                "actor_id": principal.actor_id,
                "actor_role": principal.role.value,
                "timestamp": now.isoformat(),
                "reason": reason,
            }
        )
        updated = self.transfer_repo.update_with_version(
            entity_id=transfer_id,
            expected_version=int(doc.get("version", 1)),
            extra_filter={"status": doc["status"]},
            updates={
                "status": TransferStatus.REJECTED.value,
                "previous_status": doc["status"],
                "human_approved": False,
                "rejected_by": principal.actor_id,
                "rejected_at": now,
                "rejection_reason": reason,
                "reviewed_by": principal.actor_id,
                "reviewed_at": now,
                "workflow_history": history,
            },
        )
        if not updated:
            raise ConflictError("Transfer state changed concurrently.", code="VERSION_CONFLICT")

        self.audit_service.record_workflow_event(
            entity_type="transfer",
            entity_id=transfer_id,
            action=AuditAction.TRANSFER_REJECTED,
            previous_status=doc["status"],
            new_status=TransferStatus.REJECTED.value,
            actor_id=principal.actor_id,
            actor_role=principal.role.value,
            reason=reason,
        )
        return TransferProposalResponse(**updated)

    def cancel_transfer(
        self,
        transfer_id: str,
        request: TransferCancelRequest,
        principal: AuthenticatedPrincipal,
    ) -> TransferProposalResponse:
        reason = request.reason.strip()
        if not reason:
            raise ValidationDomainError("Cancellation reason must not be empty.")
        doc = self.transfer_repo.get_by_id(transfer_id)
        if not doc:
            raise NotFoundError(f"Transfer recommendation '{transfer_id}' not found")
        self._assert_review_facility_access(principal, doc, "cancel")
        self._assert_transition(doc["status"], TransferStatus.CANCELLED.value)

        now = datetime.now(timezone.utc)
        history = list(doc.get("workflow_history", []))
        history.append(
            {
                "from": doc["status"],
                "to": TransferStatus.CANCELLED.value,
                "actor_id": principal.actor_id,
                "actor_role": principal.role.value,
                "timestamp": now.isoformat(),
                "reason": reason,
            }
        )
        updated = self.transfer_repo.update_with_version(
            entity_id=transfer_id,
            expected_version=int(doc.get("version", 1)),
            extra_filter={"status": doc["status"]},
            updates={
                "status": TransferStatus.CANCELLED.value,
                "previous_status": doc["status"],
                "cancelled_by": principal.actor_id,
                "cancelled_at": now,
                "cancellation_reason": reason,
                "workflow_history": history,
            },
        )
        if not updated:
            raise ConflictError("Transfer state changed concurrently.", code="VERSION_CONFLICT")

        self.audit_service.record_workflow_event(
            entity_type="transfer",
            entity_id=transfer_id,
            action=AuditAction.TRANSFER_CANCELLED,
            previous_status=doc["status"],
            new_status=TransferStatus.CANCELLED.value,
            actor_id=principal.actor_id,
            actor_role=principal.role.value,
            reason=reason,
        )
        return TransferProposalResponse(**updated)

    def dispatch_transfer(
        self,
        transfer_id: str,
        request: TransferDispatchRequest,
        principal: AuthenticatedPrincipal,
    ) -> TransferExecutionResponse:
        req_hash = hash_request_payload({"transfer_id": transfer_id, "dispatch_notes": request.dispatch_notes})
        cached = self.idempotency_repo.check_existing(
            operation="transfer_dispatch",
            idempotency_key=request.idempotency_key,
            entity_id=transfer_id,
            request_hash=req_hash,
        )
        if cached is not None:
            return TransferExecutionResponse(**cached)

        def _tx(session: Optional[Any]) -> dict[str, Any]:
            cached_in_tx = self.idempotency_repo.check_existing(
                operation="transfer_dispatch",
                idempotency_key=request.idempotency_key,
                entity_id=transfer_id,
                request_hash=req_hash,
                session=session,
            )
            if cached_in_tx is not None:
                return cached_in_tx

            transfer = self.transfer_repo.get_by_id(transfer_id, session=session)
            if not transfer:
                raise NotFoundError(f"Transfer recommendation '{transfer_id}' not found")

            assert_facility_access(principal, [transfer["source_facility_id"]], "dispatch transfer")
            self._assert_transition(transfer["status"], TransferStatus.IN_TRANSIT.value)

            src_fac = self.facility_repo.get_by_id(transfer["source_facility_id"], session=session)
            tgt_fac = self.facility_repo.get_by_id(transfer["target_facility_id"], session=session)
            med = self.medicine_repo.get_by_id(transfer["medicine_id"], session=session)
            if not src_fac or not tgt_fac or not med:
                raise NotFoundError("Source facility, target facility, or medicine record no longer exists.")

            qty = int(transfer["quantity"])
            donor_inv = self.inventory_repo.find_one(
                {"facility_id": transfer["source_facility_id"], "medicine_id": transfer["medicine_id"]},
                session=session,
            )
            recipient_inv = self.inventory_repo.find_one(
                {"facility_id": transfer["target_facility_id"], "medicine_id": transfer["medicine_id"]},
                session=session,
            )
            if not donor_inv or not recipient_inv:
                raise NotFoundError("Donor or recipient inventory record not found.")

            batch_id = transfer.get("batch_id")
            if not batch_id:
                raise ValidationDomainError("Transfer recommendation lacks a traceable batch_id.")
            batch = self.expiry_repo.get_by_id(batch_id, session=session)
            if not batch:
                raise NotFoundError(f"Source batch '{batch_id}' not found.")

            today = datetime.now(timezone.utc).date()
            exp_date = parse_utc_date(batch["expiry_date"])
            if exp_date < today or str(batch.get("status", "")).lower() in ("expired", "quarantined"):
                raise ValidationDomainError(
                    f"Batch '{batch['batch_number']}' is expired or quarantined and cannot be dispatched."
                )

            batch_qty = int(batch["quantity"])
            batch_res = int(batch.get("reserved_quantity", 0))
            batch_avail = InventoryService.calculate_available_stock(batch_qty, batch_res)
            if batch_avail < qty:
                raise ValidationDomainError(
                    f"Insufficient available quantity in batch '{batch['batch_number']}': available={batch_avail}, requested={qty}."
                )

            donor_on_hand = int(donor_inv["quantity_on_hand"])
            donor_reserved = int(donor_inv.get("quantity_reserved", 0))
            donor_avail = InventoryService.calculate_available_stock(donor_on_hand, donor_reserved)
            if donor_avail < qty:
                raise ValidationDomainError(
                    f"Insufficient donor available stock: available={donor_avail}, requested={qty}."
                )

            # Revalidate donor safety stock across all non-expired batches
            all_donor_batches = self.expiry_repo.list_by_facility_and_medicine(
                transfer["source_facility_id"], transfer["medicine_id"]
            )
            usable_total = 0
            for b in all_donor_batches:
                b_exp = parse_utc_date(b["expiry_date"])
                if b_exp >= today and str(b.get("status", "")).lower() not in ("expired", "quarantined"):
                    usable_total += max(0, int(b["quantity"]) - int(b.get("reserved_quantity", 0)))
            usable_effective = min(donor_avail, usable_total) if all_donor_batches else donor_avail
            safety_stock = int(donor_inv["safety_stock"])
            if usable_effective - qty < safety_stock:
                raise ValidationDomainError(
                    f"Dispatch would breach donor safety stock: usable={usable_effective}, dispatch={qty}, safety_stock={safety_stock}."
                )

            rec_on_hand = int(recipient_inv["quantity_on_hand"])
            rec_max_cap = int(recipient_inv["max_capacity"])
            if rec_on_hand + qty > rec_max_cap:
                raise ValidationDomainError(
                    f"Dispatch exceeds recipient capacity: current={rec_on_hand}, dispatch={qty}, max_capacity={rec_max_cap}."
                )

            # Mutate donor batch & inventory with optimistic concurrency CAS
            new_batch_qty = batch_qty - qty
            new_batch_status = BatchStatus.DEPLETED.value if new_batch_qty == 0 else batch["status"]
            upd_batch = self.expiry_repo.update_batch_quantity(
                batch_id=batch_id,
                new_quantity=new_batch_qty,
                reserved_quantity=batch_res,
                new_status=new_batch_status,
                expected_version=int(batch.get("version", 1)),
                session=session,
            )
            if not upd_batch:
                raise ConflictError("Donor batch modified concurrently.", code="VERSION_CONFLICT")

            new_donor_on_hand = donor_on_hand - qty
            upd_inv = self.inventory_repo.update_quantities(
                inventory_id=donor_inv["id"],
                quantity_on_hand=new_donor_on_hand,
                quantity_reserved=donor_reserved,
                expected_version=int(donor_inv.get("version", 1)),
                session=session,
            )
            if not upd_inv:
                raise ConflictError("Donor inventory modified concurrently.", code="VERSION_CONFLICT")

            now = datetime.now(timezone.utc)
            exec_ref = f"EXE-{today.isoformat()}-{uuid.uuid4().hex[:8].upper()}"

            exec_doc = self.execution_repo.insert_one(
                {
                    "transfer_id": transfer_id,
                    "proposal_code": transfer["proposal_code"],
                    "execution_reference": exec_ref,
                    "source_facility_id": transfer["source_facility_id"],
                    "target_facility_id": transfer["target_facility_id"],
                    "medicine_id": transfer["medicine_id"],
                    "batch_id": batch_id,
                    "batch_number": batch["batch_number"],
                    "dispatched_quantity": qty,
                    "actual_received_quantity": None,
                    "undelivered_quantity": 0,
                    "status": TransferStatus.IN_TRANSIT.value,
                    "dispatched_by": principal.actor_id,
                    "dispatched_at": now,
                    "idempotency_key": request.idempotency_key,
                    "is_simulated": True,
                    "data_label": "SIMULATED",
                },
                session=session,
            )

            history = list(transfer.get("workflow_history", []))
            history.append(
                {
                    "from": transfer["status"],
                    "to": TransferStatus.IN_TRANSIT.value,
                    "actor_id": principal.actor_id,
                    "actor_role": principal.role.value,
                    "timestamp": now.isoformat(),
                    "execution_reference": exec_ref,
                    "notes": request.dispatch_notes,
                }
            )
            upd_trf = self.transfer_repo.update_with_version(
                entity_id=transfer_id,
                expected_version=int(transfer.get("version", 1)),
                extra_filter={"status": TransferStatus.APPROVED.value},
                updates={
                    "status": TransferStatus.IN_TRANSIT.value,
                    "previous_status": TransferStatus.APPROVED.value,
                    "dispatched_by": principal.actor_id,
                    "dispatched_at": now,
                    "execution_reference": exec_ref,
                    "workflow_history": history,
                },
                session=session,
            )
            if not upd_trf:
                raise ConflictError("Transfer state changed concurrently during dispatch.", code="VERSION_CONFLICT")

            self.movement_repo.record_movement(
                {
                    "facility_id": transfer["source_facility_id"],
                    "medicine_id": transfer["medicine_id"],
                    "batch_id": batch_id,
                    "batch_number": batch["batch_number"],
                    "movement_type": "TRANSFER_DISPATCH_OUT",
                    "quantity_delta": -qty,
                    "before_on_hand": donor_on_hand,
                    "after_on_hand": new_donor_on_hand,
                    "entity_type": "transfer",
                    "entity_id": transfer_id,
                    "execution_reference": exec_ref,
                    "actor_id": principal.actor_id,
                },
                session=session,
            )
            self.audit_service.record_workflow_event(
                entity_type="transfer",
                entity_id=transfer_id,
                action=AuditAction.TRANSFER_DISPATCHED,
                previous_status=TransferStatus.APPROVED.value,
                new_status=TransferStatus.IN_TRANSIT.value,
                actor_id=principal.actor_id,
                actor_role=principal.role.value,
                reason=request.dispatch_notes,
                idempotency_key=request.idempotency_key,
                details={"execution_reference": exec_ref, "dispatched_quantity": qty, "batch_number": batch["batch_number"]},
                session=session,
            )
            self.idempotency_repo.save_completed(
                operation="transfer_dispatch",
                idempotency_key=request.idempotency_key,
                entity_id=transfer_id,
                request_hash=req_hash,
                response_payload=exec_doc,
                session=session,
            )
            return exec_doc

        result = run_in_transaction(self.db, _tx)
        return TransferExecutionResponse(**result)

    def complete_transfer(
        self,
        transfer_id: str,
        request: TransferCompleteRequest,
        principal: AuthenticatedPrincipal,
    ) -> TransferExecutionResponse:
        req_hash = hash_request_payload(
            {
                "transfer_id": transfer_id,
                "actual_received_quantity": request.actual_received_quantity,
                "discrepancy_reason": request.discrepancy_reason,
                "reconcile_undelivered_to_donor": request.reconcile_undelivered_to_donor,
                "allow_over_receipt_exception": request.allow_over_receipt_exception,
            }
        )
        cached = self.idempotency_repo.check_existing(
            operation="transfer_complete",
            idempotency_key=request.idempotency_key,
            entity_id=transfer_id,
            request_hash=req_hash,
        )
        if cached is not None:
            return TransferExecutionResponse(**cached)

        def _tx(session: Optional[Any]) -> dict[str, Any]:
            cached_in_tx = self.idempotency_repo.check_existing(
                operation="transfer_complete",
                idempotency_key=request.idempotency_key,
                entity_id=transfer_id,
                request_hash=req_hash,
                session=session,
            )
            if cached_in_tx is not None:
                return cached_in_tx

            transfer = self.transfer_repo.get_by_id(transfer_id, session=session)
            if not transfer:
                raise NotFoundError(f"Transfer recommendation '{transfer_id}' not found")

            assert_facility_access(principal, [transfer["target_facility_id"]], "complete transfer receipt")
            self._assert_transition(transfer["status"], TransferStatus.COMPLETED.value)

            execution = self.execution_repo.get_by_transfer_id(transfer_id, session=session)
            if not execution or execution.get("status") != TransferStatus.IN_TRANSIT.value:
                raise ConflictError("No active in-transit execution record found for transfer.", code="INVALID_EXECUTION_STATE")

            dispatched_qty = int(execution["dispatched_quantity"])
            received_qty = int(request.actual_received_quantity)
            if received_qty > dispatched_qty:
                if not request.allow_over_receipt_exception or not (request.discrepancy_reason or "").strip():
                    raise ValidationDomainError(
                        f"Actual received quantity ({received_qty}) cannot exceed dispatched quantity ({dispatched_qty}) without explicit over-receipt exception and discrepancy reason."
                    )

            undelivered_qty = max(0, dispatched_qty - received_qty)
            if undelivered_qty > 0 and not (request.discrepancy_reason or "").strip():
                raise ValidationDomainError(
                    "discrepancy_reason is required when actual_received_quantity is less than dispatched_quantity."
                )

            recipient_inv = self.inventory_repo.find_one(
                {"facility_id": transfer["target_facility_id"], "medicine_id": transfer["medicine_id"]},
                session=session,
            )
            if not recipient_inv:
                raise NotFoundError("Recipient inventory record not found.")

            rec_on_hand = int(recipient_inv["quantity_on_hand"])
            rec_reserved = int(recipient_inv.get("quantity_reserved", 0))
            rec_max_cap = int(recipient_inv["max_capacity"])
            if rec_on_hand + received_qty > rec_max_cap:
                raise ValidationDomainError(
                    f"Receipt exceeds recipient capacity: current={rec_on_hand}, received={received_qty}, max_capacity={rec_max_cap}."
                )

            src_batch = self.expiry_repo.get_by_id(execution["batch_id"], session=session)
            if not src_batch:
                raise NotFoundError(f"Source batch '{execution['batch_id']}' not found during completion.")

            now = datetime.now(timezone.utc)
            today = now.date()
            exec_ref = execution["execution_reference"]

            # 1. Update recipient inventory and create traceable batch preserving FEFO dates
            if received_qty > 0:
                new_rec_on_hand = rec_on_hand + received_qty
                upd_rec_inv = self.inventory_repo.update_quantities(
                    inventory_id=recipient_inv["id"],
                    quantity_on_hand=new_rec_on_hand,
                    quantity_reserved=rec_reserved,
                    expected_version=int(recipient_inv.get("version", 1)),
                    session=session,
                )
                if not upd_rec_inv:
                    raise ConflictError("Recipient inventory modified concurrently.", code="VERSION_CONFLICT")

                exp_date = parse_utc_date(src_batch["expiry_date"])
                days_left = (exp_date - today).days
                rec_batch_status = (
                    BatchStatus.EXPIRED.value if days_left < 0
                    else (BatchStatus.NEAR_EXPIRY.value if days_left <= 30 else BatchStatus.ACTIVE.value)
                )
                rx_batch_num = f"{src_batch['batch_number']}-RX-{exec_ref[-6:]}"
                rx_batch = self.expiry_repo.upsert_batch(
                    {
                        "batch_number": rx_batch_num,
                        "facility_id": transfer["target_facility_id"],
                        "medicine_id": transfer["medicine_id"],
                        "inventory_id": recipient_inv["id"],
                        "quantity": received_qty,
                        "reserved_quantity": 0,
                        "manufacture_date": src_batch["manufacture_date"],
                        "expiry_date": src_batch["expiry_date"],
                        "unit_cost": float(src_batch["unit_cost"]),
                        "status": rec_batch_status,
                        "is_simulated": True,
                        "data_label": "SIMULATED",
                    },
                    session=session,
                )
                self.movement_repo.record_movement(
                    {
                        "facility_id": transfer["target_facility_id"],
                        "medicine_id": transfer["medicine_id"],
                        "batch_id": rx_batch["id"],
                        "batch_number": rx_batch_num,
                        "movement_type": "TRANSFER_RECEIPT_IN",
                        "quantity_delta": received_qty,
                        "before_on_hand": rec_on_hand,
                        "after_on_hand": new_rec_on_hand,
                        "entity_type": "transfer",
                        "entity_id": transfer_id,
                        "execution_reference": exec_ref,
                        "actor_id": principal.actor_id,
                    },
                    session=session,
                )

            # 2. Safe, validated reconciliation of undelivered partial-delivery units
            if undelivered_qty > 0:
                if request.reconcile_undelivered_to_donor:
                    donor_inv = self.inventory_repo.find_one(
                        {"facility_id": transfer["source_facility_id"], "medicine_id": transfer["medicine_id"]},
                        session=session,
                    )
                    if not donor_inv:
                        raise NotFoundError("Donor inventory missing for partial delivery reconciliation.")
                    donor_on_hand = int(donor_inv["quantity_on_hand"])
                    donor_res = int(donor_inv.get("quantity_reserved", 0))
                    donor_cap = int(donor_inv["max_capacity"])
                    if donor_on_hand + undelivered_qty > donor_cap:
                        raise ValidationDomainError("Donor capacity exceeded during partial delivery return.")

                    src_exp = parse_utc_date(src_batch["expiry_date"])
                    restored_status = (
                        BatchStatus.EXPIRED.value if src_exp < today
                        else (BatchStatus.NEAR_EXPIRY.value if (src_exp - today).days <= 30 else BatchStatus.ACTIVE.value)
                    )
                    upd_src_batch = self.expiry_repo.update_batch_quantity(
                        batch_id=src_batch["id"],
                        new_quantity=int(src_batch["quantity"]) + undelivered_qty,
                        reserved_quantity=int(src_batch.get("reserved_quantity", 0)),
                        new_status=restored_status,
                        expected_version=int(src_batch.get("version", 1)),
                        session=session,
                    )
                    if not upd_src_batch:
                        raise ConflictError("Donor batch modified concurrently during reconciliation.", code="VERSION_CONFLICT")

                    new_donor_on_hand = donor_on_hand + undelivered_qty
                    upd_donor_inv = self.inventory_repo.update_quantities(
                        inventory_id=donor_inv["id"],
                        quantity_on_hand=new_donor_on_hand,
                        quantity_reserved=donor_res,
                        expected_version=int(donor_inv.get("version", 1)),
                        session=session,
                    )
                    if not upd_donor_inv:
                        raise ConflictError("Donor inventory modified concurrently during reconciliation.", code="VERSION_CONFLICT")

                    self.movement_repo.record_movement(
                        {
                            "facility_id": transfer["source_facility_id"],
                            "medicine_id": transfer["medicine_id"],
                            "batch_id": src_batch["id"],
                            "batch_number": src_batch["batch_number"],
                            "movement_type": "PARTIAL_DELIVERY_RECONCILIATION",
                            "quantity_delta": undelivered_qty,
                            "before_on_hand": donor_on_hand,
                            "after_on_hand": new_donor_on_hand,
                            "entity_type": "transfer",
                            "entity_id": transfer_id,
                            "execution_reference": exec_ref,
                            "actor_id": principal.actor_id,
                        },
                        session=session,
                    )
                    self.audit_service.record_workflow_event(
                        entity_type="transfer",
                        entity_id=transfer_id,
                        action=AuditAction.TRANSFER_PARTIAL_RECONCILED,
                        previous_status=TransferStatus.IN_TRANSIT.value,
                        new_status=TransferStatus.COMPLETED.value,
                        actor_id=principal.actor_id,
                        actor_role=principal.role.value,
                        reason=request.discrepancy_reason,
                        idempotency_key=request.idempotency_key,
                        details={"undelivered_returned_to_donor": undelivered_qty, "batch_number": src_batch["batch_number"]},
                        session=session,
                    )
                else:
                    # Explicitly log transit variance rather than silently dropping stock
                    self.movement_repo.record_movement(
                        {
                            "facility_id": transfer["target_facility_id"],
                            "medicine_id": transfer["medicine_id"],
                            "batch_id": src_batch["id"],
                            "batch_number": src_batch["batch_number"],
                            "movement_type": "IN_TRANSIT_LOSS_VARIANCE",
                            "quantity_delta": 0,
                            "before_on_hand": rec_on_hand + received_qty,
                            "after_on_hand": rec_on_hand + received_qty,
                            "entity_type": "transfer",
                            "entity_id": transfer_id,
                            "execution_reference": exec_ref,
                            "actor_id": principal.actor_id,
                        },
                        session=session,
                    )

            upd_exec = self.execution_repo.update_with_version(
                entity_id=execution["id"],
                expected_version=int(execution.get("version", 1)),
                extra_filter={"status": TransferStatus.IN_TRANSIT.value},
                updates={
                    "status": TransferStatus.COMPLETED.value,
                    "actual_received_quantity": received_qty,
                    "undelivered_quantity": undelivered_qty,
                    "discrepancy_reason": request.discrepancy_reason,
                    "completed_by": principal.actor_id,
                    "completed_at": now,
                },
                session=session,
            )
            if not upd_exec:
                raise ConflictError("Execution state modified concurrently.", code="VERSION_CONFLICT")

            history = list(transfer.get("workflow_history", []))
            history.append(
                {
                    "from": TransferStatus.IN_TRANSIT.value,
                    "to": TransferStatus.COMPLETED.value,
                    "actor_id": principal.actor_id,
                    "actor_role": principal.role.value,
                    "timestamp": now.isoformat(),
                    "actual_received_quantity": received_qty,
                    "undelivered_quantity": undelivered_qty,
                    "discrepancy_reason": request.discrepancy_reason,
                }
            )
            upd_trf = self.transfer_repo.update_with_version(
                entity_id=transfer_id,
                expected_version=int(transfer.get("version", 1)),
                extra_filter={"status": TransferStatus.IN_TRANSIT.value},
                updates={
                    "status": TransferStatus.COMPLETED.value,
                    "previous_status": TransferStatus.IN_TRANSIT.value,
                    "transfer_executed": True,
                    "completed_by": principal.actor_id,
                    "completed_at": now,
                    "actual_received_quantity": received_qty,
                    "discrepancy_reason": request.discrepancy_reason,
                    "workflow_history": history,
                },
                session=session,
            )
            if not upd_trf:
                raise ConflictError("Transfer state modified concurrently during completion.", code="VERSION_CONFLICT")

            self.audit_service.record_workflow_event(
                entity_type="transfer",
                entity_id=transfer_id,
                action=AuditAction.TRANSFER_COMPLETED,
                previous_status=TransferStatus.IN_TRANSIT.value,
                new_status=TransferStatus.COMPLETED.value,
                actor_id=principal.actor_id,
                actor_role=principal.role.value,
                reason=request.discrepancy_reason or request.completion_notes,
                idempotency_key=request.idempotency_key,
                details={
                    "execution_reference": exec_ref,
                    "dispatched_quantity": dispatched_qty,
                    "actual_received_quantity": received_qty,
                    "undelivered_quantity": undelivered_qty,
                },
                session=session,
            )
            self.idempotency_repo.save_completed(
                operation="transfer_complete",
                idempotency_key=request.idempotency_key,
                entity_id=transfer_id,
                request_hash=req_hash,
                response_payload=upd_exec,
                session=session,
            )
            return upd_exec

        result = run_in_transaction(self.db, _tx)
        return TransferExecutionResponse(**result)
