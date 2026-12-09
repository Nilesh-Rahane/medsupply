"""MongoDB repository for audit_logs collection."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import DESCENDING

from app.repositories.base import BaseRepository, prepare_document


class AuditRepository(BaseRepository):
    collection_name = "audit_logs"

    def create_log(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        doc = prepare_document(payload)
        doc.setdefault("timestamp", datetime.now(timezone.utc))
        return self.insert_one(doc, session=session)

    def list_logs(
        self,
        entity_type: Optional[str] = None,
        action: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {}
        if entity_type:
            query["entity_type"] = entity_type
        if action:
            query["action"] = action
        return self.list_paginated(query=query, page=page, page_size=page_size, sort=[("timestamp", DESCENDING)])
