"""Medicine catalog service."""

import math
from typing import Optional
from pymongo.database import Database

from app.core.exceptions import NotFoundError
from app.models.common import PaginatedResponse
from app.models.medicine import MedicineResponse
from app.repositories.medicine_repository import MedicineRepository


class MedicineService:
    """Provides validated medicine catalog queries."""

    def __init__(self, db: Database) -> None:
        self.medicine_repo = MedicineRepository(db)

    def list_medicines(
        self,
        category: Optional[str] = None,
        is_critical: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> PaginatedResponse[MedicineResponse]:
        docs, total = self.medicine_repo.list_medicines(
            category=category,
            is_critical=is_critical,
            page=page,
            page_size=page_size,
        )
        items = [MedicineResponse(**doc) for doc in docs]
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        return PaginatedResponse[MedicineResponse](
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    def get_medicine(self, medicine_id: str) -> MedicineResponse:
        doc = self.medicine_repo.get_by_id(medicine_id)
        if not doc:
            raise NotFoundError(f"Medicine '{medicine_id}' not found")
        return MedicineResponse(**doc)
