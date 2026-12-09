"""Append-only MongoDB repository for workflow_audit_logs collection."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import DESCENDING

from app.repositories.base import BaseRepository, prepare_document


class WorkflowAuditRepository(BaseRepository):
    collection_name = "workflow_audit_logs"

    def append_log(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        doc = prepare_document(payload)
        doc.setdefault("timestamp", datetime.now(timezone.utc))
        doc.setdefault("data_label", "SIMULATED")
        return self.insert_one(doc, session=session)

    def list_for_entity(
        self,
        entity_type: str,
        entity_id: str,
        page: int = 1,
        page_size: int = 100,
    ) -> tuple[list[dict[str, Any]], int]:
        return self.list_paginated(
            query={"entity_type": entity_type, "entity_id": entity_id},
            page=page,
            page_size=page_size,
            sort=[("timestamp", DESCENDING)],
        )
