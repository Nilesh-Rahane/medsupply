"""MongoDB repository for inventory collection."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import ASCENDING, ReturnDocument

from app.repositories.base import BaseRepository, normalize_id_filter, prepare_document, serialize_doc


class InventoryRepository(BaseRepository):
    collection_name = "inventory"

    def get_by_facility_and_medicine(
        self,
        facility_id: str,
        medicine_id: str,
        session: Optional[Any] = None,
    ) -> Optional[dict[str, Any]]:
        return self.find_one({"facility_id": facility_id, "medicine_id": medicine_id}, session=session)

    def list_inventory(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {}
        if facility_id:
            query["facility_id"] = facility_id
        if medicine_id:
            query["medicine_id"] = medicine_id
        return self.list_paginated(
            query=query,
            page=page,
            page_size=page_size,
            sort=[("quantity_on_hand", ASCENDING), ("facility_id", ASCENDING)],
        )

    def list_all_matching(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Fetch all matching inventory records in one query for analytics/surplus calculations."""
        query: dict[str, Any] = {}
        if facility_id:
            query["facility_id"] = facility_id
        if medicine_id:
            query["medicine_id"] = medicine_id
        return self.list_all(
            query=query,
            sort=[("facility_id", ASCENDING), ("medicine_id", ASCENDING)],
            limit=5000,
        )

    def upsert_inventory(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        doc = prepare_document(payload)
        doc["last_updated_at"] = now
        updated = self.collection.find_one_and_update(
            {"facility_id": doc["facility_id"], "medicine_id": doc["medicine_id"]},
            {"$set": doc, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        serialized = serialize_doc(updated)
        if serialized is None:
            raise RuntimeError("Failed to upsert inventory record")
        return serialized

    def update_quantities(
        self,
        inventory_id: str,
        quantity_on_hand: int,
        quantity_reserved: int,
        expected_version: Optional[int] = None,
        session: Optional[Any] = None,
    ) -> Optional[dict[str, Any]]:
        if quantity_on_hand < 0 or quantity_reserved < 0 or quantity_reserved > quantity_on_hand:
            raise ValueError("Invalid inventory quantities: negative or reserved > on_hand")
        return self.update_with_version(
            entity_id=inventory_id,
            expected_version=expected_version,
            updates={
                "quantity_on_hand": quantity_on_hand,
                "quantity_reserved": quantity_reserved,
                "last_updated_at": datetime.now(timezone.utc),
            },
            session=session,
        )
