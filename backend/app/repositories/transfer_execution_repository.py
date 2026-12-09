"""MongoDB repository for transfer_executions collection."""

from typing import Any, Optional
from pymongo import DESCENDING

from app.repositories.base import BaseRepository


class TransferExecutionRepository(BaseRepository):
    collection_name = "transfer_executions"

    def get_by_transfer_id(self, transfer_id: str, session: Optional[Any] = None) -> Optional[dict[str, Any]]:
        return self.find_one({"transfer_id": transfer_id}, session=session)

    def get_by_execution_reference(self, execution_reference: str, session: Optional[Any] = None) -> Optional[dict[str, Any]]:
        return self.find_one({"execution_reference": execution_reference}, session=session)

    def list_by_transfer(self, transfer_id: str) -> list[dict[str, Any]]:
        return self.list_all(query={"transfer_id": transfer_id}, sort=[("dispatched_at", DESCENDING)], limit=100)
