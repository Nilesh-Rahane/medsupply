"""MongoDB repository abstraction for Phase 5B RAG documents, chunk metadata, and vectors."""

from datetime import datetime, timezone
import logging
from typing import Any, Optional
import numpy as np
from pymongo import DESCENDING, ReturnDocument, UpdateOne
from pymongo.database import Database

from app.repositories.base import prepare_document, serialize_doc

logger = logging.getLogger(__name__)


class VectorRepository:
    """Stores document metadata and embeddings in MongoDB with Atlas Vector Search + local cosine modes."""

    DOCUMENTS_COLLECTION = "rag_documents"
    CHUNKS_COLLECTION = "rag_chunks"

    def __init__(self, db: Database) -> None:
        self.db = db
        self.doc_collection = db[self.DOCUMENTS_COLLECTION]
        self.chunk_collection = db[self.CHUNKS_COLLECTION]

    def get_document(self, doc_id: str) -> Optional[dict[str, Any]]:
        return serialize_doc(self.doc_collection.find_one({"doc_id": doc_id}))

    def list_documents(self) -> list[dict[str, Any]]:
        docs = [serialize_doc(d) for d in self.doc_collection.find({}).sort([("ingested_at", DESCENDING)])]
        return [d for d in docs if d is not None]

    def upsert_document(self, record: dict[str, Any]) -> dict[str, Any]:
        payload = prepare_document(record)
        payload["updated_at"] = datetime.now(timezone.utc)
        doc = self.doc_collection.find_one_and_update(
            {"doc_id": payload["doc_id"]},
            {"$set": payload, "$setOnInsert": {"created_at": payload["updated_at"]}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return serialize_doc(doc) or payload

    def upsert_chunks_incremental(
        self,
        doc_id: str,
        doc_version: str,
        chunk_records: list[dict[str, Any]],
    ) -> int:
        """Invalidate prior versions of doc_id and idempotently upsert current chunks."""
        self.chunk_collection.update_many(
            {"doc_id": doc_id, "doc_version": {"$ne": doc_version}, "is_active": True},
            {"$set": {"is_active": False, "invalidated_at": datetime.now(timezone.utc)}},
        )
        if not chunk_records:
            return 0
        ops: list[UpdateOne] = []
        now = datetime.now(timezone.utc)
        for rec in chunk_records:
            payload = prepare_document(rec)
            payload["is_active"] = True
            payload["ingested_at"] = payload.get("ingested_at") or now
            ops.append(
                UpdateOne(
                    {"chunk_id": payload["chunk_id"]},
                    {"$set": payload},
                    upsert=True,
                )
            )
        self.chunk_collection.bulk_write(ops, ordered=False)
        return len(ops)

    def delete_document(self, doc_id: str) -> dict[str, int]:
        """Remove a document and all of its stored chunks from the RAG index."""
        removed_chunks = self.chunk_collection.delete_many({"doc_id": doc_id})
        removed_docs = self.doc_collection.delete_many({"doc_id": doc_id})
        c_count = int(getattr(removed_chunks, "deleted_count", removed_chunks) or 0)
        d_count = int(getattr(removed_docs, "deleted_count", removed_docs) or 0)
        return {"documents_deleted": d_count, "chunks_deleted": c_count}

    def count_active_chunks(self) -> int:
        return int(self.chunk_collection.count_documents({"is_active": True}))

    def vector_search(
        self,
        query_vector: list[float],
        top_k: int,
        facility_scopes: list[str],
        backend_mode: str,
        atlas_index_name: str = "autoembed_index",
    ) -> list[dict[str, Any]]:
        """
        Execute vector similarity search honoring facility_scope metadata filtering.

        When backend_mode == 'atlas_vector_search', uses MongoDB Atlas $vectorSearch.
        When backend_mode == 'local_vector_cosine_dev', computes cosine similarity locally
        over active MongoDB-stored embeddings (clearly labeled as local dev fallback).
        """
        if not query_vector:
            return []

        if backend_mode == "atlas_vector_search":
            pipeline = [
                {
                    "$vectorSearch": {
                        "index": atlas_index_name,
                        "path": "embedding",
                        "queryVector": query_vector,
                        "numCandidates": max(top_k * 8, 40),
                        "limit": max(top_k * 3, 12),
                        "filter": {
                            "is_active": True,
                            "facility_scope": {"$in": facility_scopes},
                        },
                    }
                },
                {
                    "$project": {
                        "_id": 0,
                        "chunk_id": 1,
                        "doc_id": 1,
                        "doc_name": 1,
                        "section_title": 1,
                        "section_path": 1,
                        "text": 1,
                        "content_hash": 1,
                        "doc_version": 1,
                        "chunk_index": 1,
                        "metadata": 1,
                        "facility_scope": 1,
                        "ingested_at": 1,
                        "vector_score": {"$meta": "vectorSearchScore"},
                    }
                },
            ]
            return list(self.chunk_collection.aggregate(pipeline))

        # Local cosine similarity over persisted embeddings (standalone MongoDB / FakeDatabase)
        candidates = list(
            self.chunk_collection.find(
                {
                    "is_active": True,
                    "facility_scope": {"$in": facility_scopes},
                }
            )
        )
        if not candidates:
            return []

        q_vec = np.asarray(query_vector, dtype=float)
        q_norm = float(np.linalg.norm(q_vec))
        if q_norm == 0.0:
            return []

        scored: list[dict[str, Any]] = []
        for doc in candidates:
            emb = doc.get("embedding")
            if not isinstance(emb, list) or len(emb) != len(query_vector):
                continue
            d_vec = np.asarray(emb, dtype=float)
            d_norm = float(np.linalg.norm(d_vec))
            if d_norm == 0.0:
                continue
            cos_sim = float(np.dot(q_vec, d_vec) / (q_norm * d_norm))
            row = serialize_doc(doc) or dict(doc)
            row.pop("embedding", None)
            row["vector_score"] = max(0.0, min(1.0, cos_sim))
            scored.append(row)

        scored.sort(key=lambda r: r["vector_score"], reverse=True)
        return scored[: max(top_k * 3, 12)]
