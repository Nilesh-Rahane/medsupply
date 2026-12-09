"""MongoDB repository for consumption_history collection with aggregation queries."""

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from pymongo import ASCENDING, DESCENDING, UpdateOne

from app.repositories.base import BaseRepository, prepare_document


class ConsumptionRepository(BaseRepository):
    collection_name = "consumption_history"

    @staticmethod
    def _build_match_stage(
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
    ) -> dict[str, Any]:
        match: dict[str, Any] = {}
        if facility_id:
            match["facility_id"] = facility_id
        if medicine_id:
            match["medicine_id"] = medicine_id
        if start_date or end_date:
            date_filter: dict[str, Any] = {}
            if start_date:
                date_filter["$gte"] = start_date.isoformat()
            if end_date:
                date_filter["$lte"] = end_date.isoformat()
            match["date"] = date_filter
        return match

    def get_history(
        self,
        facility_id: str,
        medicine_id: str,
        days: int = 30,
    ) -> list[dict[str, Any]]:
        return self.list_all(
            query={"facility_id": facility_id, "medicine_id": medicine_id},
            sort=[("date", DESCENDING)],
            limit=days,
        )

    def get_all_history_grouped(
        self,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        days: int = 365,
    ) -> dict[tuple[str, str], list[dict[str, Any]]]:
        """Batch-fetch historical consumption grouped by (facility_id, medicine_id) in one query."""
        query: dict[str, Any] = {}
        if facility_id:
            query["facility_id"] = facility_id
        if medicine_id:
            query["medicine_id"] = medicine_id
        cutoff = (datetime.now(timezone.utc).date() - timedelta(days=days)).isoformat()
        query["date"] = {"$gte": cutoff}
        docs = self.list_all(query=query, sort=[("date", ASCENDING)], limit=25000)
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for doc in docs:
            grouped.setdefault((doc["facility_id"], doc["medicine_id"]), []).append(doc)
        return grouped

    def get_average_daily_consumption(
        self,
        facility_id: str,
        medicine_id: str,
        days: int = 30,
    ) -> float:
        records = self.get_history(facility_id=facility_id, medicine_id=medicine_id, days=days)
        if not records:
            return 0.0
        total_units = sum(float(r.get("units_consumed", 0.0)) for r in records)
        return round(total_units / len(records), 2)

    def get_consumption_summary_map(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
        default_lookback_days: int = 30,
    ) -> dict[tuple[str, str], dict[str, float]]:
        """Aggregate total and average daily consumption per (facility_id, medicine_id) in one query."""
        effective_end = end_date or datetime.now(timezone.utc).date()
        effective_start = start_date or (effective_end - timedelta(days=default_lookback_days - 1))
        match = self._build_match_stage(
            start_date=effective_start,
            end_date=effective_end,
            facility_id=facility_id,
            medicine_id=medicine_id,
        )
        pipeline: list[dict[str, Any]] = [
            {"$match": match},
            {
                "$group": {
                    "_id": {"facility_id": "$facility_id", "medicine_id": "$medicine_id"},
                    "total_consumed": {"$sum": "$units_consumed"},
                    "days_count": {"$sum": 1},
                }
            },
        ]
        summary: dict[tuple[str, str], dict[str, float]] = {}
        for row in self.collection.aggregate(pipeline):
            key_doc = row["_id"]
            days_count = int(row.get("days_count", 0))
            total_consumed = float(row.get("total_consumed", 0.0))
            avg = round(total_consumed / days_count, 2) if days_count > 0 else 0.0
            summary[(key_doc["facility_id"], key_doc["medicine_id"])] = {
                "total_consumed": round(total_consumed, 2),
                "days_count": float(days_count),
                "avg_daily_consumption": avg,
            }
        return summary

    def get_daily_trends(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Aggregate network or filtered consumption trends grouped by date."""
        match = self._build_match_stage(
            start_date=start_date,
            end_date=end_date,
            facility_id=facility_id,
            medicine_id=medicine_id,
        )
        pipeline: list[dict[str, Any]] = []
        if match:
            pipeline.append({"$match": match})
        pipeline.extend(
            [
                {
                    "$group": {
                        "_id": "$date",
                        "total_units_consumed": {"$sum": "$units_consumed"},
                        "records_count": {"$sum": 1},
                    }
                },
                {"$sort": {"_id": ASCENDING}},
            ]
        )
        return [
            {
                "date": row["_id"],
                "total_units_consumed": round(float(row["total_units_consumed"]), 2),
                "records_count": int(row["records_count"]),
            }
            for row in self.collection.aggregate(pipeline)
        ]

    def get_top_medicines_consumption(
        self,
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        facility_id: Optional[str] = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Aggregate top consumed medicines over a date range."""
        match = self._build_match_stage(
            start_date=start_date,
            end_date=end_date,
            facility_id=facility_id,
        )
        pipeline: list[dict[str, Any]] = []
        if match:
            pipeline.append({"$match": match})
        pipeline.extend(
            [
                {
                    "$group": {
                        "_id": "$medicine_id",
                        "total_units_consumed": {"$sum": "$units_consumed"},
                        "records_count": {"$sum": 1},
                    }
                },
                {"$sort": {"total_units_consumed": DESCENDING}},
                {"$limit": limit},
            ]
        )
        return [
            {
                "medicine_id": row["_id"],
                "total_units_consumed": round(float(row["total_units_consumed"]), 2),
                "records_count": int(row["records_count"]),
            }
            for row in self.collection.aggregate(pipeline)
        ]

    def upsert_record(self, payload: dict[str, Any]) -> dict[str, Any]:
        doc = prepare_document(payload)
        return self.upsert_by_key(
            {
                "facility_id": doc["facility_id"],
                "medicine_id": doc["medicine_id"],
                "date": doc["date"],
            },
            doc,
        )

    def bulk_upsert_records(self, payloads: list[dict[str, Any]]) -> int:
        """Idempotently bulk-upsert consumption history records."""
        if not payloads:
            return 0
        now = datetime.now(timezone.utc)
        operations = []
        for item in payloads:
            doc = prepare_document(item)
            doc["updated_at"] = now
            operations.append(
                UpdateOne(
                    {
                        "facility_id": doc["facility_id"],
                        "medicine_id": doc["medicine_id"],
                        "date": doc["date"],
                    },
                    {"$set": doc, "$setOnInsert": {"created_at": now}},
                    upsert=True,
                )
            )
        self.collection.bulk_write(operations, ordered=False)
        return len(operations)
