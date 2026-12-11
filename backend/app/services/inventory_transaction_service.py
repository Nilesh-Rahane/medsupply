"""Transactional hospital inventory operations: Receive Stock, Stock Outward (FEFO), Stock Adjustment, and Movement History."""

from datetime import date, datetime, timezone
import math
from typing import Any, Optional
from pymongo.database import Database

from app.core.auth import AuthenticatedPrincipal
from app.core.exceptions import ConflictError, NotFoundError, ValidationDomainError
from app.core.transactions import run_in_transaction
from app.models.common import AuditAction, BatchStatus, PaginatedResponse
from app.models.inventory import (
    InventoryMovementResponse,
    MovementType,
    ReceiveStockRequest,
    StockAdjustmentRequest,
    StockOutwardRequest,
    StockTransactionResponse,
)
from app.repositories.expiry_repository import ExpiryRepository
from app.repositories.facility_repository import FacilityRepository
from app.repositories.idempotency_repository import IdempotencyRepository, hash_request_payload
from app.repositories.inventory_movement_repository import InventoryMovementRepository
from app.repositories.inventory_repository import InventoryRepository
from app.repositories.medicine_repository import MedicineRepository
from app.services.audit_service import AuditService


def _parse_date(val: Any) -> Optional[date]:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str) and val.strip():
        return date.fromisoformat(val.strip()[:10])
    return None


class InventoryTransactionService:
    """Atomic, idempotent, facility-scoped inventory transaction workflows."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.facility_repo = FacilityRepository(db)
        self.medicine_repo = MedicineRepository(db)
        self.inventory_repo = InventoryRepository(db)
        self.expiry_repo = ExpiryRepository(db)
        self.movement_repo = InventoryMovementRepository(db)
        self.idempotency_repo = IdempotencyRepository(db)
        self.audit_service = AuditService(db)

    @staticmethod
    def _require_idempotency_key(idempotency_key: Optional[str]) -> str:
        key = (idempotency_key or "").strip()
        if not key:
            raise ValidationDomainError("Idempotency-Key header is required for inventory mutations.")
        return key

    @staticmethod
    def _to_movement_response(doc: dict[str, Any]) -> InventoryMovementResponse:
        return InventoryMovementResponse(
            id=doc["id"],
            facility_id=doc["facility_id"],
            facility_name=doc.get("facility_name", ""),
            medicine_id=doc["medicine_id"],
            medicine_name=doc.get("medicine_name", ""),
            medicine_sku=doc.get("medicine_sku", ""),
            batch_id=doc.get("batch_id"),
            batch_number=doc.get("batch_number"),
            movement_type=doc["movement_type"],
            previous_quantity=doc.get("previous_quantity", 0),
            quantity_changed=doc.get("quantity_changed", 0),
            new_quantity=doc.get("new_quantity", 0),
            actor_id=doc.get("actor_id", "system"),
            actor_role=doc.get("actor_role"),
            timestamp=doc.get("timestamp") or doc.get("created_at") or datetime.now(timezone.utc),
            reason=doc.get("reason"),
            reference_number=doc.get("reference_number"),
            idempotency_key=doc.get("idempotency_key"),
            data_label=doc.get("data_label", "OPERATIONAL"),
            details=doc.get("details", {}),
        )

    def _validate_facility_and_medicine(self, facility_id: str, medicine_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        facility = self.facility_repo.get_by_id(facility_id)
        if not facility:
            raise NotFoundError(f"Facility '{facility_id}' not found")
        medicine = self.medicine_repo.get_by_id(medicine_id)
        if not medicine:
            raise NotFoundError(f"Medicine '{medicine_id}' not found")
        return facility, medicine

    def receive_stock(
        self,
        req: ReceiveStockRequest,
        principal: AuthenticatedPrincipal,
        idempotency_key: Optional[str],
    ) -> StockTransactionResponse:
        """Receive stock inward, create/increment batch, update inventory, and log movement atomically."""
        idem_key = self._require_idempotency_key(idempotency_key)
        entity_scope = f"{req.facility_id}:{req.medicine_id}:{req.batch_number}"
        req_hash = hash_request_payload(req.model_dump(mode="json"))

        cached = self.idempotency_repo.check_existing(
            operation="inventory_receive",
            idempotency_key=idem_key,
            entity_id=entity_scope,
            request_hash=req_hash,
        )
        if cached is not None:
            return StockTransactionResponse(**cached)

        facility, medicine = self._validate_facility_and_medicine(req.facility_id, req.medicine_id)
        now = datetime.now(timezone.utc)

        def _tx(session: Optional[Any]) -> StockTransactionResponse:
            inv = self.inventory_repo.get_by_facility_and_medicine(
                req.facility_id,
                req.medicine_id,
                session=session,
            )
            if inv is None:
                safety_stock = int(medicine.get("safety_stock", 0) or 0)
                reorder_point = int(medicine.get("reorder_threshold", 0) or safety_stock)
                inv = self.inventory_repo.insert_one(
                    {
                        "facility_id": req.facility_id,
                        "medicine_id": req.medicine_id,
                        "quantity_on_hand": req.quantity_received,
                        "quantity_reserved": 0,
                        "safety_stock": safety_stock,
                        "reorder_point": reorder_point,
                        "max_capacity": max(req.quantity_received * 2, safety_stock * 4, 1000),
                        "lead_time_days": int(medicine.get("default_lead_time_days", 7) or 7),
                        "version": 1,
                        "is_simulated": False,
                        "data_label": "OPERATIONAL",
                        "created_at": now,
                        "last_updated_at": now,
                    },
                    session=session,
                )
            else:
                new_on_hand = int(inv["quantity_on_hand"]) + req.quantity_received
                updated_inv = self.inventory_repo.update_quantities(
                    inventory_id=inv["id"],
                    quantity_on_hand=new_on_hand,
                    quantity_reserved=int(inv.get("quantity_reserved", 0)),
                    expected_version=int(inv.get("version", 1)),
                    session=session,
                )
                if not updated_inv:
                    raise ConflictError("Concurrent inventory update detected; please retry.")
                inv = updated_inv

            existing_batch = self.expiry_repo.get_by_natural_key(
                req.facility_id,
                req.medicine_id,
                req.batch_number,
                session=session,
            )
            if existing_batch is not None:
                existing_exp = _parse_date(existing_batch.get("expiry_date"))
                if existing_exp and existing_exp != req.expiry_date:
                    raise ConflictError(
                        f"Batch '{req.batch_number}' already exists with a different expiry date ({existing_exp})."
                    )
                prev_batch_qty = int(existing_batch["quantity"])
                new_batch_qty = prev_batch_qty + req.quantity_received
                updated_batch = self.expiry_repo.update_batch_quantity(
                    batch_id=existing_batch["id"],
                    new_quantity=new_batch_qty,
                    reserved_quantity=int(existing_batch.get("reserved_quantity", 0)),
                    new_status=BatchStatus.ACTIVE.value,
                    expected_version=int(existing_batch.get("version", 1)),
                    session=session,
                )
                if not updated_batch:
                    raise ConflictError("Concurrent batch update detected; please retry.")
                batch = updated_batch
            else:
                prev_batch_qty = 0
                new_batch_qty = req.quantity_received
                batch = self.expiry_repo.create_batch(
                    {
                        "batch_number": req.batch_number,
                        "facility_id": req.facility_id,
                        "medicine_id": req.medicine_id,
                        "inventory_id": inv["id"],
                        "quantity": req.quantity_received,
                        "reserved_quantity": 0,
                        "manufacture_date": req.manufacture_date,
                        "expiry_date": req.expiry_date,
                        "unit_cost": req.unit_purchase_price,
                        "supplier": req.supplier,
                        "purchase_order_reference": req.purchase_order_reference,
                        "invoice_number": req.invoice_number,
                        "received_date": req.received_date,
                        "status": BatchStatus.ACTIVE.value,
                        "is_simulated": False,
                        "data_label": "OPERATIONAL",
                        "created_at": now,
                    },
                    session=session,
                )

            ref_num = req.invoice_number or req.purchase_order_reference or req.batch_number
            movement_doc = self.movement_repo.record_movement(
                {
                    "entity_type": "batch",
                    "entity_id": batch["id"],
                    "facility_id": req.facility_id,
                    "facility_name": facility.get("name", ""),
                    "medicine_id": req.medicine_id,
                    "medicine_name": medicine.get("name", ""),
                    "medicine_sku": medicine.get("sku", ""),
                    "batch_id": batch["id"],
                    "batch_number": req.batch_number,
                    "movement_type": MovementType.INWARD.value,
                    "previous_quantity": prev_batch_qty,
                    "quantity_changed": req.quantity_received,
                    "new_quantity": new_batch_qty,
                    "actor_id": principal.actor_id,
                    "actor_role": principal.role.value,
                    "timestamp": now,
                    "reason": req.remarks or f"Received from {req.supplier}",
                    "reference_number": ref_num,
                    "idempotency_key": idem_key,
                    "data_label": "OPERATIONAL",
                    "details": {
                        "supplier": req.supplier,
                        "purchase_order_reference": req.purchase_order_reference,
                        "invoice_number": req.invoice_number,
                        "unit_purchase_price": req.unit_purchase_price,
                        "received_date": req.received_date.isoformat(),
                        "expiry_date": req.expiry_date.isoformat(),
                    },
                },
                session=session,
            )

            self.audit_service.record_action(
                action=AuditAction.STOCK_RECEIVED,
                entity_type="inventory",
                entity_id=inv["id"],
                actor=principal.actor_id,
                before_state={"batch_quantity": prev_batch_qty},
                after_state={"batch_quantity": new_batch_qty, "inventory_on_hand": inv["quantity_on_hand"]},
                metadata={"batch_number": req.batch_number, "idempotency_key": idem_key},
                session=session,
            )

            on_hand = int(inv["quantity_on_hand"])
            available = on_hand - int(inv.get("quantity_reserved", 0))
            response = StockTransactionResponse(
                movement_type=MovementType.INWARD,
                facility_id=req.facility_id,
                medicine_id=req.medicine_id,
                inventory_on_hand=on_hand,
                inventory_available=available,
                movements=[self._to_movement_response(movement_doc)],
                idempotency_key=idem_key,
                message=f"Received {req.quantity_received} units into batch {req.batch_number}.",
            )
            self.idempotency_repo.save_completed(
                operation="inventory_receive",
                idempotency_key=idem_key,
                entity_id=entity_scope,
                request_hash=req_hash,
                response_payload=response.model_dump(mode="json"),
                session=session,
            )
            return response

        return run_in_transaction(self.db, _tx)

    def issue_stock(
        self,
        req: StockOutwardRequest,
        principal: AuthenticatedPrincipal,
        idempotency_key: Optional[str],
    ) -> StockTransactionResponse:
        """Record authorized stock outward using FEFO or explicit non-expired batch selection."""
        idem_key = self._require_idempotency_key(idempotency_key)
        entity_scope = f"{req.facility_id}:{req.medicine_id}"
        req_hash = hash_request_payload(req.model_dump(mode="json"))

        cached = self.idempotency_repo.check_existing(
            operation="inventory_outward",
            idempotency_key=idem_key,
            entity_id=entity_scope,
            request_hash=req_hash,
        )
        if cached is not None:
            return StockTransactionResponse(**cached)

        facility, medicine = self._validate_facility_and_medicine(req.facility_id, req.medicine_id)
        today = datetime.now(timezone.utc).date()
        now = datetime.now(timezone.utc)

        def _tx(session: Optional[Any]) -> StockTransactionResponse:
            inv = self.inventory_repo.get_by_facility_and_medicine(
                req.facility_id,
                req.medicine_id,
                session=session,
            )
            if not inv:
                raise ValidationDomainError("No inventory record exists for this facility and medicine.")
            inv_available = int(inv["quantity_on_hand"]) - int(inv.get("quantity_reserved", 0))
            if inv_available < req.quantity_issued:
                raise ValidationDomainError(
                    f"Insufficient available inventory ({inv_available} available, {req.quantity_issued} requested)."
                )

            batches = self.expiry_repo.list_all_fefo(
                facility_id=req.facility_id,
                medicine_id=req.medicine_id,
                session=session,
            )
            eligible: list[dict[str, Any]] = []
            for b in batches:
                exp = _parse_date(b.get("expiry_date"))
                b_status = str(b.get("status", "active")).lower()
                b_avail = int(b.get("quantity", 0)) - int(b.get("reserved_quantity", 0))
                if b_avail <= 0:
                    continue
                if b_status in {"expired", "depleted", "quarantined"} or (exp and exp <= today):
                    continue
                eligible.append(b)

            allocations: list[tuple[dict[str, Any], int]] = []
            if req.batch_id:
                target = next((b for b in batches if b["id"] == req.batch_id), None)
                if not target:
                    raise NotFoundError(f"Batch '{req.batch_id}' not found for this facility and medicine.")
                exp = _parse_date(target.get("expiry_date"))
                if str(target.get("status", "")).lower() == "expired" or (exp and exp <= today):
                    raise ValidationDomainError("Cannot issue stock from an expired batch.")
                t_avail = int(target.get("quantity", 0)) - int(target.get("reserved_quantity", 0))
                if t_avail < req.quantity_issued:
                    raise ValidationDomainError(
                        f"Selected batch has only {t_avail} available units ({req.quantity_issued} requested)."
                    )
                allocations.append((target, req.quantity_issued))
            else:
                remaining = req.quantity_issued
                for b in eligible:
                    if remaining <= 0:
                        break
                    b_avail = int(b["quantity"]) - int(b.get("reserved_quantity", 0))
                    take = min(remaining, b_avail)
                    allocations.append((b, take))
                    remaining -= take
                if remaining > 0:
                    raise ValidationDomainError(
                        f"Insufficient non-expired batch stock ({req.quantity_issued - remaining} eligible, {req.quantity_issued} requested)."
                    )

            movement_responses: list[InventoryMovementResponse] = []
            for b, take_qty in allocations:
                prev_qty = int(b["quantity"])
                new_qty = prev_qty - take_qty
                new_status = BatchStatus.DEPLETED.value if new_qty == 0 else b.get("status", BatchStatus.ACTIVE.value)
                updated_batch = self.expiry_repo.update_batch_quantity(
                    batch_id=b["id"],
                    new_quantity=new_qty,
                    reserved_quantity=int(b.get("reserved_quantity", 0)),
                    new_status=new_status,
                    expected_version=int(b.get("version", 1)),
                    session=session,
                )
                if not updated_batch:
                    raise ConflictError("Concurrent batch update detected; please retry.")

                m_doc = self.movement_repo.record_movement(
                    {
                        "entity_type": "batch",
                        "entity_id": b["id"],
                        "facility_id": req.facility_id,
                        "facility_name": facility.get("name", ""),
                        "medicine_id": req.medicine_id,
                        "medicine_name": medicine.get("name", ""),
                        "medicine_sku": medicine.get("sku", ""),
                        "batch_id": b["id"],
                        "batch_number": b["batch_number"],
                        "movement_type": MovementType.OUTWARD.value,
                        "previous_quantity": prev_qty,
                        "quantity_changed": -take_qty,
                        "new_quantity": new_qty,
                        "actor_id": principal.actor_id,
                        "actor_role": principal.role.value,
                        "timestamp": now,
                        "reason": req.remarks or req.issue_type.value,
                        "reference_number": req.reference_number,
                        "idempotency_key": idem_key,
                        "data_label": "OPERATIONAL",
                        "details": {
                            "issue_type": req.issue_type.value,
                            "issue_date": req.issue_date.isoformat(),
                            "authorized_by": req.authorized_by or principal.actor_id,
                            "fefo_auto": req.batch_id is None,
                        },
                    },
                    session=session,
                )
                movement_responses.append(self._to_movement_response(m_doc))

            new_on_hand = int(inv["quantity_on_hand"]) - req.quantity_issued
            updated_inv = self.inventory_repo.update_quantities(
                inventory_id=inv["id"],
                quantity_on_hand=new_on_hand,
                quantity_reserved=int(inv.get("quantity_reserved", 0)),
                expected_version=int(inv.get("version", 1)),
                session=session,
            )
            if not updated_inv:
                raise ConflictError("Concurrent inventory update detected; please retry.")

            self.audit_service.record_action(
                action=AuditAction.STOCK_ISSUED,
                entity_type="inventory",
                entity_id=inv["id"],
                actor=principal.actor_id,
                before_state={"quantity_on_hand": int(inv["quantity_on_hand"])},
                after_state={"quantity_on_hand": new_on_hand},
                metadata={
                    "issue_type": req.issue_type.value,
                    "reference_number": req.reference_number,
                    "idempotency_key": idem_key,
                },
                session=session,
            )

            available_after = new_on_hand - int(updated_inv.get("quantity_reserved", 0))
            response = StockTransactionResponse(
                movement_type=MovementType.OUTWARD,
                facility_id=req.facility_id,
                medicine_id=req.medicine_id,
                inventory_on_hand=new_on_hand,
                inventory_available=available_after,
                movements=movement_responses,
                idempotency_key=idem_key,
                message=f"Issued {req.quantity_issued} units across {len(allocations)} batch(es).",
            )
            self.idempotency_repo.save_completed(
                operation="inventory_outward",
                idempotency_key=idem_key,
                entity_id=entity_scope,
                request_hash=req_hash,
                response_payload=response.model_dump(mode="json"),
                session=session,
            )
            return response

        return run_in_transaction(self.db, _tx)

    def adjust_stock(
        self,
        req: StockAdjustmentRequest,
        principal: AuthenticatedPrincipal,
        idempotency_key: Optional[str],
    ) -> StockTransactionResponse:
        """Record an authorized physical stock count adjustment on a specific batch."""
        idem_key = self._require_idempotency_key(idempotency_key)
        entity_scope = f"{req.facility_id}:{req.medicine_id}:{req.batch_id}"
        req_hash = hash_request_payload(req.model_dump(mode="json"))

        cached = self.idempotency_repo.check_existing(
            operation="inventory_adjust",
            idempotency_key=idem_key,
            entity_id=entity_scope,
            request_hash=req_hash,
        )
        if cached is not None:
            return StockTransactionResponse(**cached)

        facility, medicine = self._validate_facility_and_medicine(req.facility_id, req.medicine_id)
        now = datetime.now(timezone.utc)

        def _tx(session: Optional[Any]) -> StockTransactionResponse:
            batch = self.expiry_repo.get_by_id(req.batch_id, session=session)
            if not batch or batch.get("facility_id") != req.facility_id or batch.get("medicine_id") != req.medicine_id:
                raise NotFoundError(f"Batch '{req.batch_id}' not found for this facility and medicine.")

            reserved_batch = int(batch.get("reserved_quantity", 0))
            if req.counted_quantity < reserved_batch:
                raise ValidationDomainError(
                    f"Counted quantity ({req.counted_quantity}) cannot be less than reserved batch quantity ({reserved_batch})."
                )

            prev_batch_qty = int(batch["quantity"])
            diff = req.counted_quantity - prev_batch_qty

            inv = self.inventory_repo.get_by_facility_and_medicine(
                req.facility_id,
                req.medicine_id,
                session=session,
            )
            if not inv:
                raise NotFoundError("Inventory record not found for this facility and medicine.")

            new_inv_on_hand = int(inv["quantity_on_hand"]) + diff
            inv_reserved = int(inv.get("quantity_reserved", 0))
            if new_inv_on_hand < inv_reserved or new_inv_on_hand < 0:
                raise ValidationDomainError("Adjustment would result in invalid or negative inventory balance.")

            new_status = BatchStatus.DEPLETED.value if req.counted_quantity == 0 else batch.get("status", BatchStatus.ACTIVE.value)
            updated_batch = self.expiry_repo.update_batch_quantity(
                batch_id=batch["id"],
                new_quantity=req.counted_quantity,
                reserved_quantity=reserved_batch,
                new_status=new_status,
                expected_version=int(batch.get("version", 1)),
                session=session,
            )
            if not updated_batch:
                raise ConflictError("Concurrent batch update detected; please retry.")

            updated_inv = self.inventory_repo.update_quantities(
                inventory_id=inv["id"],
                quantity_on_hand=new_inv_on_hand,
                quantity_reserved=inv_reserved,
                expected_version=int(inv.get("version", 1)),
                session=session,
            )
            if not updated_inv:
                raise ConflictError("Concurrent inventory update detected; please retry.")

            movement_doc = self.movement_repo.record_movement(
                {
                    "entity_type": "batch",
                    "entity_id": batch["id"],
                    "facility_id": req.facility_id,
                    "facility_name": facility.get("name", ""),
                    "medicine_id": req.medicine_id,
                    "medicine_name": medicine.get("name", ""),
                    "medicine_sku": medicine.get("sku", ""),
                    "batch_id": batch["id"],
                    "batch_number": batch["batch_number"],
                    "movement_type": MovementType.ADJUSTMENT.value,
                    "previous_quantity": prev_batch_qty,
                    "quantity_changed": diff,
                    "new_quantity": req.counted_quantity,
                    "actor_id": principal.actor_id,
                    "actor_role": principal.role.value,
                    "timestamp": now,
                    "reason": req.reason,
                    "reference_number": req.supporting_reference,
                    "idempotency_key": idem_key,
                    "data_label": "OPERATIONAL",
                    "details": {
                        "system_quantity": prev_batch_qty,
                        "counted_quantity": req.counted_quantity,
                        "difference": diff,
                        "authorized_by": req.authorized_by or principal.actor_id,
                        "remarks": req.remarks,
                    },
                },
                session=session,
            )

            self.audit_service.record_action(
                action=AuditAction.INVENTORY_ADJUSTED,
                entity_type="inventory",
                entity_id=inv["id"],
                actor=principal.actor_id,
                before_state={"batch_quantity": prev_batch_qty, "inventory_on_hand": int(inv["quantity_on_hand"])},
                after_state={"batch_quantity": req.counted_quantity, "inventory_on_hand": new_inv_on_hand},
                metadata={"reason": req.reason, "supporting_reference": req.supporting_reference, "idempotency_key": idem_key},
                session=session,
            )

            response = StockTransactionResponse(
                movement_type=MovementType.ADJUSTMENT,
                facility_id=req.facility_id,
                medicine_id=req.medicine_id,
                inventory_on_hand=new_inv_on_hand,
                inventory_available=new_inv_on_hand - inv_reserved,
                movements=[self._to_movement_response(movement_doc)],
                idempotency_key=idem_key,
                message=f"Adjusted batch {batch['batch_number']} from {prev_batch_qty} to {req.counted_quantity}.",
            )
            self.idempotency_repo.save_completed(
                operation="inventory_adjust",
                idempotency_key=idem_key,
                entity_id=entity_scope,
                request_hash=req_hash,
                response_payload=response.model_dump(mode="json"),
                session=session,
            )
            return response

        return run_in_transaction(self.db, _tx)

    def list_movements(
        self,
        allowed_facility_ids: Optional[set[str]] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        movement_type: Optional[MovementType] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> PaginatedResponse[InventoryMovementResponse]:
        docs, total = self.movement_repo.list_movements(
            allowed_facility_ids=allowed_facility_ids,
            facility_id=facility_id,
            medicine_id=medicine_id,
            batch_id=batch_id,
            movement_type=movement_type.value if movement_type else None,
            start_date=start_date,
            end_date=end_date,
            search=search,
            page=page,
            page_size=page_size,
        )
        items = [self._to_movement_response(d) for d in docs]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[InventoryMovementResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )
