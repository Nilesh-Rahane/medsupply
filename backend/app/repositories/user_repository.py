"""MongoDB repository for MedSupply user accounts (never returns plaintext passwords)."""

from datetime import datetime, timezone
from typing import Any, Optional
from pymongo import DESCENDING, ReturnDocument
from pymongo.database import Database

from app.repositories.base import BaseRepository, normalize_id_filter, prepare_document, serialize_doc


class UserRepository(BaseRepository):
    collection_name = "users"

    def find_by_id(self, user_id: str) -> Optional[dict[str, Any]]:
        """Lookup user by document ID."""
        doc = self.collection.find_one(normalize_id_filter(user_id))
        return serialize_doc(doc)

    def find_by_identifier(self, identifier: str) -> Optional[dict[str, Any]]:
        """Lookup user by normalized username or email."""
        norm = identifier.strip().lower()
        doc = self.collection.find_one({"$or": [{"username": norm}, {"email": norm}]})
        return serialize_doc(doc)

    def list_users(self, status: Optional[str] = None, limit: int = 200) -> list[dict[str, Any]]:
        """List user accounts sorted newest first (caller must strip password_hash)."""
        query: dict[str, Any] = {}
        if status:
            if status == "approved":
                query["$or"] = [
                    {"status": {"$in": ["approved", "active"]}},
                    {"status": {"$exists": False}, "is_active": True},
                ]
            else:
                query["status"] = status
        cursor = self.collection.find(query).sort([("created_at", DESCENDING)]).limit(limit)
        return [doc for raw in cursor if (doc := serialize_doc(raw)) is not None]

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

    def update_user_fields(self, user_id: str, fields: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Update specific fields on an existing user document by ID."""
        data = prepare_document(fields)
        data["updated_at"] = datetime.now(timezone.utc)
        doc = self.collection.find_one_and_update(
            normalize_id_filter(user_id),
            {"$set": data},
            return_document=ReturnDocument.AFTER,
        )
        return serialize_doc(doc)
