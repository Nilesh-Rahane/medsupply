"""Append-only MongoDB repository for inventory_movements collection."""

from datetime import date, datetime, timezone
from typing import Any, Optional
from pymongo import DESCENDING

from app.repositories.base import BaseRepository, prepare_document


class InventoryMovementRepository(BaseRepository):
    collection_name = "inventory_movements"

    def record_movement(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        doc = prepare_document(payload)
        doc.setdefault("created_at", datetime.now(timezone.utc))
        doc.setdefault("timestamp", doc["created_at"])
        doc.setdefault("data_label", "OPERATIONAL")
        return self.insert_one(doc, session=session)

    def list_by_entity(self, entity_type: str, entity_id: str) -> list[dict[str, Any]]:
        return self.list_all(
            query={"entity_type": entity_type, "entity_id": entity_id},
            sort=[("created_at", DESCENDING)],
            limit=200,
        )

    def list_movements(
        self,
        allowed_facility_ids: Optional[set[str]] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        movement_type: Optional[str] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {}
        if facility_id:
            query["facility_id"] = facility_id
        if medicine_id:
            query["medicine_id"] = medicine_id
        if batch_id:
            query["batch_id"] = batch_id
        if movement_type:
            query["movement_type"] = movement_type

        docs = self.list_all(query=query, sort=[("created_at", DESCENDING)], limit=5000)

        filtered: list[dict[str, Any]] = []
        needle = search.strip().lower() if search and search.strip() else ""
        for doc in docs:
            if allowed_facility_ids is not None and doc.get("facility_id") not in allowed_facility_ids:
                continue
            ts = doc.get("timestamp") or doc.get("created_at")
            if isinstance(ts, str):
                try:
                    ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except ValueError:
                    ts = None
            if start_date and isinstance(ts, datetime) and ts.date() < start_date:
                continue
            if end_date and isinstance(ts, datetime) and ts.date() > end_date:
                continue
            if needle:
                haystack = " ".join(
                    str(doc.get(k) or "")
                    for k in ("medicine_name", "medicine_sku", "facility_name", "batch_number", "reference_number", "reason", "actor_id")
                ).lower()
                if needle not in haystack:
                    continue
            filtered.append(doc)

        total = len(filtered)
        start = (page - 1) * page_size
        return filtered[start : start + page_size], total
