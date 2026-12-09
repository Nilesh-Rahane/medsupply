"""Append-only MongoDB repository for inventory_movements collection."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import DESCENDING

from app.repositories.base import BaseRepository, prepare_document


class InventoryMovementRepository(BaseRepository):
    collection_name = "inventory_movements"

    def record_movement(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        doc = prepare_document(payload)
        doc.setdefault("created_at", datetime.now(timezone.utc))
        doc.setdefault("data_label", "SIMULATED")
        return self.insert_one(doc, session=session)

    def list_by_entity(self, entity_type: str, entity_id: str) -> list[dict[str, Any]]:
        return self.list_all(
            query={"entity_type": entity_type, "entity_id": entity_id},
            sort=[("created_at", DESCENDING)],
            limit=200,
        )
