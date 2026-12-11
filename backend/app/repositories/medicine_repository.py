"""MongoDB repository for medicines collection."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import ASCENDING, ReturnDocument

from app.repositories.base import BaseRepository, normalize_id_filter, prepare_document, serialize_doc


class MedicineRepository(BaseRepository):
    collection_name = "medicines"

    def get_by_sku(self, sku: str) -> Optional[dict[str, Any]]:
        return self.find_one({"sku": sku.strip().upper()})

    def list_medicines(
        self,
        category: Optional[str] = None,
        is_critical: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {}
        if category:
            query["category"] = category
        if is_critical is not None:
            query["is_critical"] = is_critical
        return self.list_paginated(query=query, page=page, page_size=page_size, sort=[("sku", ASCENDING)])

    def list_all_medicines(
        self,
        category: Optional[str] = None,
        is_critical: Optional[bool] = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if category:
            query["category"] = category
        if is_critical is not None:
            query["is_critical"] = is_critical
        return self.list_all(query=query, sort=[("sku", ASCENDING)], limit=2000)

    def create_medicine(self, payload: dict[str, Any]) -> dict[str, Any]:
        doc = prepare_document(payload)
        now = datetime.now(timezone.utc)
        doc.setdefault("created_at", now)
        doc["updated_at"] = now
        return self.insert_one(doc)

    def update_medicine(self, medicine_id: str, updates: dict[str, Any]) -> Optional[dict[str, Any]]:
        doc = prepare_document(updates)
        doc["updated_at"] = datetime.now(timezone.utc)
        updated = self.collection.find_one_and_update(
            normalize_id_filter(medicine_id),
            {"$set": doc},
            return_document=ReturnDocument.AFTER,
        )
        return serialize_doc(updated)

    def upsert_medicine(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.upsert_by_key({"sku": payload["sku"]}, payload)
