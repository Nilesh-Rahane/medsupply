"""Healthcare facility management service."""

import math
from typing import Optional
from pymongo.database import Database

from app.core.exceptions import NotFoundError
from app.models.common import PaginatedResponse
from app.models.facility import FacilityResponse
from app.repositories.facility_repository import FacilityRepository


class FacilityService:
    """Provides validated facility queries."""

    def __init__(self, db: Database) -> None:
        self.facility_repo = FacilityRepository(db)

    def list_facilities(
        self,
        region: Optional[str] = None,
        facility_type: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
        allowed_facility_ids: Optional[set[str]] = None,
    ) -> PaginatedResponse[FacilityResponse]:
        if allowed_facility_ids is not None:
            all_docs, _ = self.facility_repo.list_facilities(
                region=region,
                facility_type=facility_type,
                page=1,
                page_size=1000,
            )
            filtered = [doc for doc in all_docs if doc.get("id") in allowed_facility_ids]
            total = len(filtered)
            start_idx = (page - 1) * page_size
            docs = filtered[start_idx : start_idx + page_size]
        else:
            docs, total = self.facility_repo.list_facilities(
                region=region,
                facility_type=facility_type,
                page=page,
                page_size=page_size,
            )
        items = [FacilityResponse(**doc) for doc in docs]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[FacilityResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_facility(self, facility_id: str) -> FacilityResponse:
        doc = self.facility_repo.get_by_id(facility_id)
        if not doc:
            raise NotFoundError(f"Facility '{facility_id}' not found")
        return FacilityResponse(**doc)
