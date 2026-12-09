"""MongoDB repository for facilities collection."""

from typing import Any, Optional
from pymongo import ASCENDING

from app.repositories.base import BaseRepository, serialize_doc


class FacilityRepository(BaseRepository):
    collection_name = "facilities"

    def get_by_code(self, code: str) -> Optional[dict[str, Any]]:
        return self.find_one({"code": code})

    def list_facilities(
        self,
        region: Optional[str] = None,
        facility_type: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        query: dict[str, Any] = {}
        if region:
            query["region"] = region
        if facility_type:
            query["type"] = facility_type
        return self.list_paginated(query=query, page=page, page_size=page_size, sort=[("code", ASCENDING)])

    def get_by_ids(self, facility_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not facility_ids:
            return {}
        docs = self.list_all(limit=500)
        wanted = set(facility_ids)
        return {doc["id"]: doc for doc in docs if doc["id"] in wanted}

    def upsert_facility(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.upsert_by_key({"code": payload["code"]}, payload)
