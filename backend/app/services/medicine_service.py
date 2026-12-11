"""Medicine catalog service with Master CRUD, duplicate SKU protection, and audit logging."""

import math
from typing import Optional
from pymongo.database import Database

from app.core.exceptions import ConflictError, NotFoundError
from app.models.common import AuditAction, PaginatedResponse
from app.models.medicine import MedicineCreateRequest, MedicineResponse, MedicineUpdateRequest
from app.repositories.medicine_repository import MedicineRepository
from app.services.audit_service import AuditService


class MedicineService:
    """Provides validated medicine catalog queries and Admin CRUD operations."""

    def __init__(self, db: Database) -> None:
        self.medicine_repo = MedicineRepository(db)
        self.audit_service = AuditService(db)

    def list_medicines(
        self,
        category: Optional[str] = None,
        is_critical: Optional[bool] = None,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> PaginatedResponse[MedicineResponse]:
        if search and search.strip():
            needle = search.strip().lower()
            all_docs = self.medicine_repo.list_all_medicines(category=category, is_critical=is_critical)
            filtered = [
                doc for doc in all_docs
                if needle in (doc.get("name") or "").lower()
                or needle in (doc.get("generic_name") or "").lower()
                or needle in (doc.get("sku") or "").lower()
                or needle in (doc.get("manufacturer") or "").lower()
            ]
            total = len(filtered)
            start = (page - 1) * page_size
            docs = filtered[start : start + page_size]
        else:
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

    def create_medicine(self, req: MedicineCreateRequest, actor: str) -> MedicineResponse:
        """Create a new operational medicine record with unique SKU enforcement."""
        if self.medicine_repo.get_by_sku(req.sku):
            raise ConflictError(f"Medicine with SKU '{req.sku}' already exists.")

        payload = req.model_dump()
        payload["is_simulated"] = False
        payload["data_label"] = "OPERATIONAL"
        created = self.medicine_repo.create_medicine(payload)

        self.audit_service.record_action(
            action=AuditAction.MEDICINE_CREATED,
            entity_type="medicine",
            entity_id=created["id"],
            actor=actor,
            after_state={"sku": created["sku"], "name": created["name"], "data_label": "OPERATIONAL"},
        )
        return MedicineResponse(**created)

    def update_medicine(
        self,
        medicine_id: str,
        req: MedicineUpdateRequest,
        actor: str,
    ) -> MedicineResponse:
        """Update an existing medicine record with duplicate SKU protection."""
        existing = self.medicine_repo.get_by_id(medicine_id)
        if not existing:
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        updates = req.model_dump(exclude_unset=True)
        if not updates:
            return MedicineResponse(**existing)

        if "sku" in updates and updates["sku"] != existing.get("sku"):
            dup = self.medicine_repo.get_by_sku(updates["sku"])
            if dup and dup["id"] != medicine_id:
                raise ConflictError(f"Medicine with SKU '{updates['sku']}' already exists.")

        updated = self.medicine_repo.update_medicine(medicine_id, updates)
        if not updated:
            raise NotFoundError(f"Medicine '{medicine_id}' not found")

        self.audit_service.record_action(
            action=AuditAction.MEDICINE_UPDATED,
            entity_type="medicine",
            entity_id=medicine_id,
            actor=actor,
            before_state={"sku": existing.get("sku"), "name": existing.get("name")},
            after_state={"sku": updated.get("sku"), "name": updated.get("name")},
        )
        return MedicineResponse(**updated)
