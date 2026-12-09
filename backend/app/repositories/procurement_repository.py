"""MongoDB repository for procurement_orders collection."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import DESCENDING, ReturnDocument

from app.repositories.base import BaseRepository, prepare_document, serialize_doc


class ProcurementRepository(BaseRepository):
    collection_name = "procurement_orders"

    def list_orders(
        self,
        status: Optional[str] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        urgency: Optional[str] = None,
        run_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {}
        if status:
            query["status"] = status
        if facility_id:
            query["facility_id"] = facility_id
        if medicine_id:
            query["medicine_id"] = medicine_id
        if urgency:
            query["urgency"] = urgency
        if run_id:
            query["run_id"] = run_id
        return self.list_paginated(query=query, page=page, page_size=page_size, sort=[("created_at", DESCENDING)])

    def upsert_order(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        doc = prepare_document(payload)
        now = datetime.now(timezone.utc)
        doc["updated_at"] = now
        updated = self.collection.find_one_and_update(
            {"po_number": doc["po_number"]},
            {"$set": doc, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        serialized = serialize_doc(updated)
        if serialized is None:
            raise RuntimeError("Failed to upsert procurement order")
        return serialized

    def get_incoming_stock_map(self, reference_date: Optional[str] = None) -> dict[tuple[str, str], list[dict[str, Any]]]:
        """Fetch ordered/approved incoming procurement orders grouped by (facility_id, medicine_id)."""
        orders = self.list_all(limit=2000)
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for order in orders:
            if order.get("status") not in ("ordered", "approved"):
                continue
            exp_date = str(order.get("expected_delivery_date", ""))
            if reference_date and exp_date and exp_date < reference_date:
                continue
            grouped.setdefault((order["facility_id"], order["medicine_id"]), []).append(order)
        return grouped
