"""Immutable audit log and append-only workflow audit trail service."""

from datetime import datetime, timezone
import math
from typing import Any, Optional
from pymongo.database import Database

from app.core.exceptions import NotFoundError
from app.models.common import AuditAction, PaginatedResponse
from app.models.report import AuditLogCreate, AuditLogResponse, WorkflowAuditLogResponse
from app.repositories.audit_repository import AuditRepository
from app.repositories.transfer_repository import TransferRepository
from app.repositories.workflow_audit_repository import WorkflowAuditRepository


class AuditService:
    """Records and queries immutable audit trail events."""

    def __init__(self, db: Database) -> None:
        self.audit_repo = AuditRepository(db)
        self.workflow_audit_repo = WorkflowAuditRepository(db)
        self.transfer_repo = TransferRepository(db)

    def record_action(
        self,
        action: AuditAction,
        entity_type: str,
        entity_id: str,
        actor: str = "system",
        before_state: Optional[dict[str, Any]] = None,
        after_state: Optional[dict[str, Any]] = None,
        metadata: Optional[dict[str, Any]] = None,
        session: Optional[Any] = None,
    ) -> AuditLogResponse:
        entry = AuditLogCreate(
            actor=actor,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before_state=before_state,
            after_state=after_state,
            metadata=metadata or {},
        )
        saved = self.audit_repo.create_log(entry.model_dump(), session=session)
        return AuditLogResponse(**saved)

    def record_workflow_event(
        self,
        entity_type: str,
        entity_id: str,
        action: AuditAction,
        previous_status: Optional[str],
        new_status: str,
        actor_id: str,
        actor_role: str,
        reason: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        details: Optional[dict[str, Any]] = None,
        session: Optional[Any] = None,
    ) -> WorkflowAuditLogResponse:
        """Append an immutable workflow state-transition audit log entry."""
        now = datetime.now(timezone.utc)
        doc = {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "action": action.value,
            "previous_status": previous_status,
            "new_status": new_status,
            "actor_id": actor_id,
            "actor_role": actor_role,
            "timestamp": now,
            "reason": reason,
            "idempotency_key": idempotency_key,
            "data_label": "SIMULATED",
            "details": details or {},
        }
        saved = self.workflow_audit_repo.append_log(doc, session=session)
        return WorkflowAuditLogResponse(**saved)

    def get_transfer_audit_trail(
        self,
        transfer_id: str,
        page: int = 1,
        page_size: int = 100,
    ) -> PaginatedResponse[WorkflowAuditLogResponse]:
        """Return sanitized append-only audit trail for a transfer recommendation."""
        if not self.transfer_repo.get_by_id(transfer_id):
            raise NotFoundError(f"Transfer '{transfer_id}' not found")
        docs, total = self.workflow_audit_repo.list_for_entity(
            entity_type="transfer",
            entity_id=transfer_id,
            page=page,
            page_size=page_size,
        )
        items = [WorkflowAuditLogResponse(**d) for d in docs]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[WorkflowAuditLogResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def list_logs(
        self,
        entity_type: Optional[str] = None,
        action: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[AuditLogResponse], int]:
        docs, total = self.audit_repo.list_logs(
            entity_type=entity_type,
            action=action,
            page=page,
            page_size=page_size,
        )
        return [AuditLogResponse(**doc) for doc in docs], total
