"""Hybrid semantic vector + lexical retriever with strict threshold, RBAC metadata scope, and honest degradation."""

from dataclasses import dataclass, field
import logging
import re
import time
from typing import Any, Optional
from pymongo.database import Database

from app.ai.rag.embeddings import EmbeddingClient
from app.ai.rag.rag_config import RAGConfig
from app.ai.rag.vector_repository import VectorRepository

logger = logging.getLogger(__name__)

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from",
    "how", "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "what", "when",
    "where", "which", "why", "with", "work", "used", "using",
}


def _tokenize_keywords(text: str) -> set[str]:
    tokens = {tok.lower() for tok in re.findall(r"[A-Za-z0-9\-_]{2,}", text)}
    return {t for t in tokens if t not in _STOPWORDS}


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    doc_name: str
    section_title: str
    section_path: str
    text: str
    content_hash: str
    doc_version: str
    facility_scope: str
    vector_score: float
    lexical_score: float
    hybrid_score: float
    ingested_at: str


@dataclass
class RagRetrievalResult:
    chunks: list[RetrievedChunk] = field(default_factory=list)
    rag_status: str = "not_requested"
    vector_backend: str = "local_vector_cosine_dev"
    embedding_used: bool = False
    embedding_latency_ms: float = 0.0
    retrieval_latency_ms: float = 0.0
    degraded_reason: Optional[str] = None
    candidates_evaluated: int = 0


class HybridRagRetriever:
    """Combines vector similarity, lexical overlap, section matching, and RBAC metadata filters."""

    def __init__(
        self,
        db: Database,
        embedding_client: Optional[EmbeddingClient] = None,
        config: Optional[RAGConfig] = None,
    ) -> None:
        self.db = db
        self.config = config or RAGConfig.from_settings()
        self.embedding_client = embedding_client or EmbeddingClient(self.config)
        self.vector_repo = VectorRepository(db)

    async def retrieve(
        self,
        query: str,
        authorized_facility_ids: list[str],
        top_k: Optional[int] = None,
        similarity_threshold: Optional[float] = None,
    ) -> RagRetrievalResult:
        """Retrieve relevant, deduplicated, RBAC-scoped documentation chunks above similarity threshold."""
        start = time.perf_counter()
        k = top_k if top_k is not None else self.config.top_k
        threshold = similarity_threshold if similarity_threshold is not None else self.config.similarity_threshold
        backend = self.config.resolved_vector_backend
        facility_scopes = ["global", *authorized_facility_ids]

        try:
            active_count = self.vector_repo.count_active_chunks()
        except Exception as exc:
            logger.warning("RAG vector store unavailable during count check: %s", type(exc).__name__)
            return RagRetrievalResult(
                chunks=[],
                rag_status="degraded_vector_store_unavailable",
                vector_backend=backend,
                embedding_used=False,
                retrieval_latency_ms=round((time.perf_counter() - start) * 1000.0, 2),
                degraded_reason="Vector store is unavailable; continuing with structured services only.",
            )

        if active_count == 0:
            return RagRetrievalResult(
                chunks=[],
                rag_status="no_ingested_documents",
                vector_backend=backend,
                embedding_used=False,
                retrieval_latency_ms=round((time.perf_counter() - start) * 1000.0, 2),
                degraded_reason="No RAG documents are indexed yet.",
            )

        emb_res = await self.embedding_client.embed_texts([query], task_type="RETRIEVAL_QUERY")
        if not emb_res.ok or not emb_res.vectors:
            return RagRetrievalResult(
                chunks=[],
                rag_status="degraded_embeddings_unavailable",
                vector_backend=backend,
                embedding_used=False,
                embedding_latency_ms=emb_res.latency_ms,
                retrieval_latency_ms=round((time.perf_counter() - start) * 1000.0, 2),
                degraded_reason=emb_res.error_message or "Embedding service unavailable.",
            )

        query_vector = emb_res.vectors[0]
        try:
            raw_candidates = self.vector_repo.vector_search(
                query_vector=query_vector,
                top_k=k,
                facility_scopes=facility_scopes,
                backend_mode=backend,
                atlas_index_name=self.config.atlas_vector_index,
            )
        except Exception as exc:
            logger.warning("RAG vector search failed: %s", type(exc).__name__)
            return RagRetrievalResult(
                chunks=[],
                rag_status="degraded_vector_store_unavailable",
                vector_backend=backend,
                embedding_used=True,
                embedding_latency_ms=emb_res.latency_ms,
                retrieval_latency_ms=round((time.perf_counter() - start) * 1000.0, 2),
                degraded_reason="Vector search query failed; falling back to structured data.",
            )

        q_keywords = _tokenize_keywords(query)
        ranked: list[RetrievedChunk] = []
        seen_hashes: set[str] = set()

        for row in raw_candidates:
            c_hash = str(row.get("content_hash", ""))
            if c_hash and c_hash in seen_hashes:
                continue

            vec_score = max(0.0, min(1.0, float(row.get("vector_score", 0.0))))
            # Reject clearly unrelated vector candidates even if lexical overlap happens by chance
            if vec_score < max(0.25, threshold * 0.65):
                continue

            text_body = str(row.get("text", ""))
            section_title = str(row.get("section_title", ""))
            doc_tokens = _tokenize_keywords(text_body)
            sec_tokens = _tokenize_keywords(section_title)

            if q_keywords:
                lex_overlap = len(q_keywords & doc_tokens) / max(1, min(len(q_keywords), 6))
                sec_bonus = 0.08 if (q_keywords & sec_tokens) else 0.0
            else:
                lex_overlap = 0.0
                sec_bonus = 0.0
            lex_score = min(1.0, lex_overlap)

            hybrid_score = round(min(1.0, 0.78 * vec_score + 0.22 * lex_score + sec_bonus), 4)
            if hybrid_score < threshold:
                continue

            seen_hashes.add(c_hash)
            ranked.append(
                RetrievedChunk(
                    chunk_id=str(row.get("chunk_id", "")),
                    doc_id=str(row.get("doc_id", "")),
                    doc_name=str(row.get("doc_name", "")),
                    section_title=section_title,
                    section_path=str(row.get("section_path", section_title)),
                    text=text_body,
                    content_hash=c_hash,
                    doc_version=str(row.get("doc_version", "")),
                    facility_scope=str(row.get("facility_scope", "global")),
                    vector_score=round(vec_score, 4),
                    lexical_score=round(lex_score, 4),
                    hybrid_score=hybrid_score,
                    ingested_at=str(row.get("ingested_at", "")),
                )
            )

        ranked.sort(key=lambda c: c.hybrid_score, reverse=True)
        selected = ranked[:k]
        total_ms = round((time.perf_counter() - start) * 1000.0, 2)

        if not selected:
            status = "no_relevant_context"
        elif backend == "atlas_vector_search":
            status = "operational_atlas_vector"
        else:
            status = "local_vector_cosine_dev"

        logger.info(
            "Hybrid RAG retrieval completed",
            extra={
                "extra_data": {
                    "rag_status": status,
                    "vector_backend": backend,
                    "candidates_evaluated": len(raw_candidates),
                    "chunks_selected": len(selected),
                    "embedding_latency_ms": emb_res.latency_ms,
                    "retrieval_latency_ms": total_ms,
                }
            },
        )
        return RagRetrievalResult(
            chunks=selected,
            rag_status=status,
            vector_backend=backend,
            embedding_used=True,
            embedding_latency_ms=emb_res.latency_ms,
            retrieval_latency_ms=total_ms,
            candidates_evaluated=len(raw_candidates),
        )
