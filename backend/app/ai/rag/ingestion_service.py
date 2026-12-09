"""Controlled incremental document ingestion service for Phase 5B RAG."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from pathlib import Path
import time
from typing import Any, Optional
from pymongo.database import Database

from app.ai.rag.chunker import DocumentChunk, chunk_document
from app.ai.rag.document_loader import LoadedDocument, load_allowlisted_documents
from app.ai.rag.embeddings import EmbeddingClient
from app.ai.rag.rag_config import ALLOWED_DOCUMENTS, RAGConfig
from app.ai.rag.vector_repository import VectorRepository
from app.core.exceptions import AppError

logger = logging.getLogger(__name__)


@dataclass
class IngestionReport:
    status: str
    docs_scanned: int
    docs_ingested: int
    docs_skipped_unchanged: int
    chunks_upserted: int
    embedding_model: str
    embedding_dimensionality: int
    vector_backend: str
    embedding_latency_ms: float
    total_latency_ms: float
    ingested_doc_ids: list[str] = field(default_factory=list)
    skipped_doc_ids: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class RagIngestionService:
    """Ingests allowlisted documentation incrementally using content hashes and embeddings."""

    def __init__(
        self,
        db: Database,
        embedding_client: Optional[EmbeddingClient] = None,
        config: Optional[RAGConfig] = None,
        docs_root: Optional[Path] = None,
        allowlist: Optional[dict[str, dict[str, Any]]] = None,
    ) -> None:
        self.db = db
        self.config = config or RAGConfig.from_settings()
        self.embedding_client = embedding_client or EmbeddingClient(self.config)
        self.vector_repo = VectorRepository(db)
        self.docs_root = docs_root
        self.allowlist = allowlist

    async def ingest_allowlisted(
        self,
        doc_ids: Optional[list[str]] = None,
        force_reindex: bool = False,
    ) -> IngestionReport:
        """Load allowlisted docs, skip unchanged content hashes, embed changed chunks, and store cleanly."""
        start = time.perf_counter()
        docs: list[LoadedDocument] = load_allowlisted_documents(
            doc_ids=doc_ids,
            docs_root=self.docs_root,
            allowlist=self.allowlist,
        )

        docs_ingested = 0
        docs_skipped = 0
        chunks_upserted = 0
        total_emb_latency = 0.0
        ingested_ids: list[str] = []
        skipped_ids: list[str] = []
        errors: list[str] = []

        for doc in docs:
            existing = self.vector_repo.get_document(doc.doc_id)
            if (
                not force_reindex
                and existing is not None
                and existing.get("content_hash") == doc.content_hash
                and existing.get("embedding_model") == self.config.embedding_model
                and int(existing.get("embedding_dimensionality", 0)) == self.config.embedding_dimensionality
            ):
                docs_skipped += 1
                skipped_ids.append(doc.doc_id)
                continue

            chunks: list[DocumentChunk] = chunk_document(
                doc,
                chunk_size_chars=self.config.chunk_size_chars,
                chunk_overlap_chars=self.config.chunk_overlap_chars,
            )
            if not chunks:
                docs_skipped += 1
                skipped_ids.append(doc.doc_id)
                continue

            emb_res = await self.embedding_client.embed_texts(
                [c.text for c in chunks],
                task_type="RETRIEVAL_DOCUMENT",
            )
            total_emb_latency += emb_res.latency_ms
            if not emb_res.ok:
                errors.append(f"{doc.doc_id}: {emb_res.error_code or 'embedding_failed'}")
                continue

            now = datetime.now(timezone.utc)
            doc_version = doc.content_hash[:12]
            chunk_records: list[dict[str, Any]] = []
            for chunk, vector in zip(chunks, emb_res.vectors):
                chunk_records.append(
                    {
                        "chunk_id": chunk.chunk_id,
                        "doc_id": chunk.doc_id,
                        "doc_name": chunk.doc_name,
                        "section_title": chunk.section_title,
                        "section_path": chunk.section_path,
                        "text": chunk.text,
                        "content_hash": chunk.content_hash,
                        "doc_version": doc_version,
                        "chunk_index": chunk.chunk_index,
                        "metadata": chunk.metadata,
                        "facility_scope": chunk.facility_scope,
                        "embedding": vector,
                        "embedding_model": emb_res.model,
                        "embedding_dim": emb_res.dimensionality,
                        "ingested_at": now,
                    }
                )

            upserted = self.vector_repo.upsert_chunks_incremental(
                doc_id=doc.doc_id,
                doc_version=doc_version,
                chunk_records=chunk_records,
            )
            self.vector_repo.upsert_document(
                {
                    "doc_id": doc.doc_id,
                    "doc_name": doc.doc_name,
                    "doc_type": doc.doc_type,
                    "content_hash": doc.content_hash,
                    "doc_version": doc_version,
                    "chunk_count": upserted,
                    "embedding_model": emb_res.model,
                    "embedding_dimensionality": emb_res.dimensionality,
                    "facility_scope": str(doc.metadata.get("facility_scope", "global")),
                    "status": "indexed",
                    "ingested_at": now,
                }
            )
            docs_ingested += 1
            chunks_upserted += upserted
            ingested_ids.append(doc.doc_id)

        total_latency = round((time.perf_counter() - start) * 1000.0, 2)
        status = "ok"
        if errors and docs_ingested == 0:
            status = "failed"
        elif errors:
            status = "partial_with_errors"

        logger.info(
            "RAG ingestion finished",
            extra={
                "extra_data": {
                    "status": status,
                    "docs_scanned": len(docs),
                    "docs_ingested": docs_ingested,
                    "docs_skipped": docs_skipped,
                    "chunks_upserted": chunks_upserted,
                    "embedding_latency_ms": round(total_emb_latency, 2),
                    "total_latency_ms": total_latency,
                }
            },
        )
        return IngestionReport(
            status=status,
            docs_scanned=len(docs),
            docs_ingested=docs_ingested,
            docs_skipped_unchanged=docs_skipped,
            chunks_upserted=chunks_upserted,
            embedding_model=self.config.embedding_model,
            embedding_dimensionality=self.config.embedding_dimensionality,
            vector_backend=self.config.resolved_vector_backend,
            embedding_latency_ms=round(total_emb_latency, 2),
            total_latency_ms=total_latency,
            ingested_doc_ids=ingested_ids,
            skipped_doc_ids=skipped_ids,
            errors=errors,
        )

    def delete_document(self, doc_id: str) -> dict[str, int]:
        return self.vector_repo.delete_document(doc_id)

    def get_status(self) -> dict[str, Any]:
        try:
            docs = self.vector_repo.list_documents()
            active_chunks = self.vector_repo.count_active_chunks()
            return {
                "available": True,
                "vector_backend": self.config.resolved_vector_backend,
                "atlas_vector_search_enabled": self.config.resolved_vector_backend == "atlas_vector_search",
                "embeddings_configured": self.config.embeddings_configured,
                "embedding_model": self.config.embedding_model,
                "embedding_dimensionality": self.config.embedding_dimensionality,
                "indexed_documents_count": len(docs),
                "active_chunks_count": active_chunks,
                "allowlisted_documents": list((self.allowlist or ALLOWED_DOCUMENTS).keys()),
            }
        except Exception as exc:
            raise AppError(
                f"RAG store status check failed: {exc}",
                code="RAG_STORE_UNAVAILABLE",
                status_code=503,
            ) from exc
