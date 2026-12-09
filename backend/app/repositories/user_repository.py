"""MongoDB repository for MedSupply user accounts (never returns plaintext passwords)."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import ReturnDocument
from pymongo.database import Database

from app.repositories.base import BaseRepository, prepare_document, serialize_doc


class UserRepository(BaseRepository):
    collection_name = "users"

    def find_by_identifier(self, identifier: str) -> Optional[dict[str, Any]]:
        """Lookup user by normalized username or email."""
        norm = identifier.strip().lower()
        doc = self.collection.find_one({"$or": [{"username": norm}, {"email": norm}]})
        return serialize_doc(doc)

    def create_or_update_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist user record with hashed password without exposing password_hash in callers unnecessarily."""
        data = prepare_document(payload)
        now = datetime.now(timezone.utc)
        data["updated_at"] = now
        doc = self.collection.find_one_and_update(
            {"username": data["username"]},
            {"$set": data, "$setOnInsert": {"created_at": now}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return serialize_doc(doc) or data
