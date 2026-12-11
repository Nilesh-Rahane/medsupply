"""MongoDB repository for expiry_batches collection with FEFO sorting."""

from datetime import date
from typing import Any, Optional
from pymongo import ASCENDING

from app.repositories.base import BaseRepository, prepare_document


class ExpiryRepository(BaseRepository):
    collection_name = "expiry_batches"

    def list_by_facility_and_medicine(
        self,
        facility_id: str,
        medicine_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {"facility_id": facility_id}
        if medicine_id:
            query["medicine_id"] = medicine_id
        return self.list_all(query=query, sort=[("expiry_date", ASCENDING)], limit=1000)

    def list_all_fefo(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        max_expiry_date: Optional[date] = None,
        min_expiry_date: Optional[date] = None,
        session: Optional[Any] = None,
    ) -> list[dict[str, Any]]:
        """Retrieve batches sorted First-Expiry-First-Out (FEFO) in a single query."""
        query: dict[str, Any] = {}
        if facility_id:
            query["facility_id"] = facility_id
        if medicine_id:
            query["medicine_id"] = medicine_id
        if max_expiry_date or min_expiry_date:
            date_filter: dict[str, Any] = {}
            if min_expiry_date:
                date_filter["$gte"] = min_expiry_date.isoformat()
            if max_expiry_date:
                date_filter["$lte"] = max_expiry_date.isoformat()
            query["expiry_date"] = date_filter
        return self.list_all(
            query=query,
            sort=[("expiry_date", ASCENDING), ("batch_number", ASCENDING)],
            limit=5000,
            session=session,
        )

    def get_by_natural_key(
        self,
        facility_id: str,
        medicine_id: str,
        batch_number: str,
        session: Optional[Any] = None,
    ) -> Optional[dict[str, Any]]:
        return self.find_one(
            {
                "facility_id": facility_id,
                "medicine_id": medicine_id,
                "batch_number": batch_number,
            },
            session=session,
        )

    def create_batch(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        doc = prepare_document(payload)
        doc.setdefault("version", 1)
        return self.insert_one(doc, session=session)

    def upsert_batch(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        doc = prepare_document(payload)
        return self.upsert_by_key(
            {
                "facility_id": doc["facility_id"],
                "medicine_id": doc["medicine_id"],
                "batch_number": doc["batch_number"],
            },
            doc,
            session=session,
        )

    def update_batch_quantity(
        self,
        batch_id: str,
        new_quantity: int,
        reserved_quantity: int,
        new_status: Optional[str] = None,
        expected_version: Optional[int] = None,
        session: Optional[Any] = None,
    ) -> Optional[dict[str, Any]]:
        if new_quantity < 0 or reserved_quantity < 0 or reserved_quantity > new_quantity:
            raise ValueError("Invalid batch quantities: negative or reserved > quantity")
        updates: dict[str, Any] = {
            "quantity": new_quantity,
            "reserved_quantity": reserved_quantity,
        }
        if new_status is not None:
            updates["status"] = new_status
        return self.update_with_version(
            entity_id=batch_id,
            expected_version=expected_version,
            updates=updates,
            session=session,
        )
