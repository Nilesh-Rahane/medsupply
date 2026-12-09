"""MongoDB repository for medicines collection."""

from typing import Any, Optional
from pymongo import ASCENDING

from app.repositories.base import BaseRepository


class MedicineRepository(BaseRepository):
    collection_name = "medicines"

    def get_by_sku(self, sku: str) -> Optional[dict[str, Any]]:
        return self.find_one({"sku": sku})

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

    def upsert_medicine(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.upsert_by_key({"sku": payload["sku"]}, payload)
