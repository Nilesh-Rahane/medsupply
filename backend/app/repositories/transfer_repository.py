"""MongoDB repository for transfer_proposals collection."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import DESCENDING, ReturnDocument

from app.core.exceptions import ConflictError
from app.repositories.base import BaseRepository, prepare_document, serialize_doc


class TransferRepository(BaseRepository):
    collection_name = "transfer_proposals"

    def list_proposals(
        self,
        status: Optional[str] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        run_id: Optional[str] = None,
        allowed_facility_ids: Optional[list[str]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {}
        if status:
            query["status"] = status
        if medicine_id:
            query["medicine_id"] = medicine_id
        if run_id:
            query["run_id"] = run_id

        if facility_id or allowed_facility_ids is not None:
            all_docs = self.list_all(
                query=query,
                sort=[("optimization_score", DESCENDING), ("created_at", DESCENDING)],
                limit=2000,
            )
            filtered = all_docs
            if allowed_facility_ids is not None:
                allowed_set = set(allowed_facility_ids)
                filtered = [
                    d
                    for d in filtered
                    if d.get("source_facility_id") in allowed_set
                    and d.get("target_facility_id") in allowed_set
                ]
            if facility_id:
                filtered = [
                    d
                    for d in filtered
                    if d.get("source_facility_id") == facility_id
                    or d.get("target_facility_id") == facility_id
                ]
            total = len(filtered)
            start = (page - 1) * page_size
            return filtered[start : start + page_size], total

        return self.list_paginated(
            query=query,
            page=page,
            page_size=page_size,
            sort=[("optimization_score", DESCENDING), ("created_at", DESCENDING)],
        )

    def get_approved_incoming_transfer_map(self) -> dict[tuple[str, str], int]:
        """Return quantities for approved/in_transit incoming transfers per (target_facility_id, medicine_id)."""
        docs = self.list_all(limit=2000)
        incoming: dict[tuple[str, str], int] = {}
        for d in docs:
            if d.get("status") in ("approved", "in_transit"):
                key = (d["target_facility_id"], d["medicine_id"])
                incoming[key] = incoming.get(key, 0) + int(d.get("quantity", 0))
        return incoming

    def upsert_proposal(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        doc = prepare_document(payload)
        existing = self.find_one({"proposal_code": doc["proposal_code"]}, session=session)
        if existing is not None and existing.get("status") != "pending":
            raise ConflictError(
                f"Proposal '{doc['proposal_code']}' already exists with non-pending status '{existing.get('status')}' and cannot be overwritten.",
                code="PROPOSAL_STATUS_CONFLICT",
            )
        now = datetime.now(timezone.utc)
        doc["updated_at"] = now
        updated = self.collection.find_one_and_update(
            {"proposal_code": doc["proposal_code"]},
            {"$set": doc, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        serialized = serialize_doc(updated)
        if serialized is None:
            raise RuntimeError("Failed to upsert transfer proposal")
        return serialized
