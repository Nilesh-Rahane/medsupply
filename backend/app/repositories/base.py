"""Shared PyMongo repository base class with session support and optimistic concurrency."""

from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Optional
from bson import ObjectId
from bson.errors import InvalidId
from pymongo import ASCENDING, ReturnDocument
from pymongo.collection import Collection
from pymongo.database import Database


def normalize_id_filter(entity_id: str) -> dict[str, Any]:
    """Build a parameterized _id filter supporting ObjectId hex strings and string IDs."""
    try:
        return {"_id": ObjectId(entity_id)}
    except (InvalidId, TypeError):
        return {"_id": entity_id}


def prepare_document(data: dict[str, Any]) -> dict[str, Any]:
    """Convert Pydantic/Python types (Enum, pure date) into PyMongo-safe primitives."""
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, Enum):
            cleaned[key] = value.value
        elif isinstance(value, datetime):
            cleaned[key] = value
        elif isinstance(value, date):
            cleaned[key] = value.isoformat()
        elif isinstance(value, dict):
            cleaned[key] = prepare_document(value)
        elif isinstance(value, list):
            cleaned[key] = [
                prepare_document(item) if isinstance(item, dict)
                else (item.value if isinstance(item, Enum)
                      else (item.isoformat() if isinstance(item, date) and not isinstance(item, datetime) else item))
                for item in value
            ]
        else:
            cleaned[key] = value
    return cleaned


def serialize_doc(doc: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Convert a MongoDB document into a JSON/Pydantic-friendly dict with string `id`."""
    if doc is None:
        return None
    result = dict(doc)
    raw_id = result.pop("_id", None)
    if raw_id is not None:
        result["id"] = str(raw_id)
    return result


class BaseRepository:
    """Base PyMongo Data Access Object for MedSupply collections."""

    collection_name: str = ""

    def __init__(self, db: Database) -> None:
        if not self.collection_name:
            raise ValueError("collection_name must be defined on repository subclass")
        self.db = db
        self.collection: Collection = db[self.collection_name]

    def get_by_id(self, entity_id: str, session: Optional[Any] = None) -> Optional[dict[str, Any]]:
        """Fetch a single document by ID, returning None if missing."""
        kwargs = {"session": session} if session is not None else {}
        doc = self.collection.find_one(normalize_id_filter(entity_id), **kwargs)
        return serialize_doc(doc)

    def find_one(self, query: dict[str, Any], session: Optional[Any] = None) -> Optional[dict[str, Any]]:
        """Fetch a single document matching a parameterized query."""
        kwargs = {"session": session} if session is not None else {}
        return serialize_doc(self.collection.find_one(query, **kwargs))

    def list_paginated(
        self,
        query: Optional[dict[str, Any]] = None,
        page: int = 1,
        page_size: int = 20,
        sort: Optional[list[tuple[str, int]]] = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """Return (items, total_count) with deterministic pagination."""
        filters = query or {}
        total = self.collection.count_documents(filters)
        skip = (page - 1) * page_size
        cursor = self.collection.find(filters)
        if sort:
            cursor = cursor.sort(sort)
        else:
            cursor = cursor.sort([("_id", ASCENDING)])
        items = [serialize_doc(doc) for doc in cursor.skip(skip).limit(page_size)]
        return [item for item in items if item is not None], total

    def list_all(
        self,
        query: Optional[dict[str, Any]] = None,
        sort: Optional[list[tuple[str, int]]] = None,
        limit: int = 1000,
        session: Optional[Any] = None,
    ) -> list[dict[str, Any]]:
        """Return all matching documents up to a safe cap."""
        filters = query or {}
        kwargs = {"session": session} if session is not None else {}
        cursor = self.collection.find(filters, **kwargs)
        if sort:
            cursor = cursor.sort(sort)
        return [doc for doc in (serialize_doc(d) for d in cursor.limit(limit)) if doc is not None]

    def insert_one(self, payload: dict[str, Any], session: Optional[Any] = None) -> dict[str, Any]:
        """Insert a single document and return the serialized representation."""
        doc = prepare_document(payload)
        kwargs = {"session": session} if session is not None else {}
        result = self.collection.insert_one(doc, **kwargs)
        inserted = self.collection.find_one({"_id": result.inserted_id}, **kwargs)
        serialized = serialize_doc(inserted)
        if serialized is None:
            raise RuntimeError(f"Failed to retrieve inserted document in {self.collection_name}")
        return serialized

    def upsert_by_key(
        self,
        key_filter: dict[str, Any],
        payload: dict[str, Any],
        set_on_insert: Optional[dict[str, Any]] = None,
        session: Optional[Any] = None,
    ) -> dict[str, Any]:
        """Idempotently insert or update a document keyed by natural unique filter."""
        now = datetime.now(timezone.utc)
        doc = prepare_document(payload)
        doc["updated_at"] = now
        insert_defaults = prepare_document(set_on_insert or {"created_at": now})
        kwargs = {"session": session} if session is not None else {}
        updated = self.collection.find_one_and_update(
            key_filter,
            {"$set": doc, "$setOnInsert": insert_defaults},
            upsert=True,
            return_document=ReturnDocument.AFTER,
            **kwargs,
        )
        serialized = serialize_doc(updated)
        if serialized is None:
            raise RuntimeError(f"Upsert failed in {self.collection_name}")
        return serialized

    def update_with_version(
        self,
        entity_id: str,
        expected_version: Optional[int],
        updates: dict[str, Any],
        extra_filter: Optional[dict[str, Any]] = None,
        session: Optional[Any] = None,
    ) -> Optional[dict[str, Any]]:
        """Atomically update a document with optimistic concurrency version check."""
        filt = normalize_id_filter(entity_id)
        if extra_filter:
            filt.update(extra_filter)
        if expected_version is not None:
            if expected_version == 1:
                # Backward-compatible with Phase 1-4A seeded documents that pre-date explicit version field
                filt["$or"] = [{"version": 1}, {"version": {"$exists": False}}]
            else:
                filt["version"] = expected_version

        doc = prepare_document(updates)
        doc["updated_at"] = datetime.now(timezone.utc)
        next_version = (expected_version or 1) + 1
        doc["version"] = next_version

        kwargs = {"session": session} if session is not None else {}
        updated = self.collection.find_one_and_update(
            filt,
            {"$set": doc},
            return_document=ReturnDocument.AFTER,
            **kwargs,
        )
        return serialize_doc(updated)

    def count(self, query: Optional[dict[str, Any]] = None) -> int:
        """Count documents matching filter."""
        return self.collection.count_documents(query or {})
