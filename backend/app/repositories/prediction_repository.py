"""MongoDB repository for prediction_results collection."""

from datetime import date, datetime, timezone
from typing import Any, Optional
from pymongo import DESCENDING, ReturnDocument, UpdateOne

from app.repositories.base import BaseRepository, prepare_document, serialize_doc


class PredictionRepository(BaseRepository):
    collection_name = "prediction_results"

    def list_predictions(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        risk_level: Optional[str] = None,
        horizon_days: Optional[int] = None,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        only_latest: bool = True,
        allowed_facility_ids: Optional[list[str]] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {}
        if only_latest:
            query["is_latest"] = True
        if facility_id:
            query["facility_id"] = facility_id
        elif allowed_facility_ids is not None:
            query["facility_id"] = {"$in": allowed_facility_ids}
        if medicine_id:
            query["medicine_id"] = medicine_id
        if risk_level:
            query["risk_level"] = risk_level
        if horizon_days is not None:
            query["forecast_horizon_days"] = horizon_days
        if start_date or end_date:
            date_filter: dict[str, Any] = {}
            if start_date:
                date_filter["$gte"] = start_date.isoformat()
            if end_date:
                date_filter["$lte"] = end_date.isoformat()
            query["run_date"] = date_filter

        return self.list_paginated(
            query=query,
            page=page,
            page_size=page_size,
            sort=[("risk_score", DESCENDING), ("generated_at", DESCENDING)],
        )

    def upsert_run_prediction(
        self,
        payload: dict[str, Any],
        session: Optional[Any] = None,
    ) -> dict[str, Any]:
        """
        Persist a prediction snapshot keyed by (run_id, facility_id, medicine_id, forecast_horizon_days),
        atomically demoting prior is_latest=True records for that (facility_id, medicine_id, horizon)
        so historical snapshots are never overwritten.
        """
        doc = prepare_document(payload)
        now = datetime.now(timezone.utc)
        doc["generated_at"] = now
        doc["is_latest"] = True

        self.collection.update_many(
            {
                "facility_id": doc["facility_id"],
                "medicine_id": doc["medicine_id"],
                "forecast_horizon_days": doc["forecast_horizon_days"],
                "is_latest": True,
                "run_id": {"$ne": doc["run_id"]},
            },
            {"$set": {"is_latest": False}},
            session=session,
        )

        upsert_filter = (
            {
                "run_id": doc["run_id"],
                "facility_id": doc["facility_id"],
                "medicine_id": doc["medicine_id"],
                "forecast_horizon_days": doc["forecast_horizon_days"],
            }
            if doc.get("idempotency_key")
            else {
                "run_date": doc["run_date"],
                "facility_id": doc["facility_id"],
                "medicine_id": doc["medicine_id"],
                "forecast_horizon_days": doc["forecast_horizon_days"],
            }
        )
        updated = self.collection.find_one_and_update(
            upsert_filter,
            {"$set": doc, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            session=session,
        )
        serialized = serialize_doc(updated)
        if serialized is None:
            raise RuntimeError("Failed to persist prediction result")
        return serialized

    def get_pair_forecasts(self, facility_id: str, medicine_id: str) -> list[dict[str, Any]]:
        """Retrieve latest predictions across all horizons for a specific (facility_id, medicine_id)."""
        return self.list_all(
            query={"facility_id": facility_id, "medicine_id": medicine_id, "is_latest": True},
            sort=[("forecast_horizon_days", 1)],
            limit=20,
        )

    def save_prediction(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.upsert_run_prediction(payload)
