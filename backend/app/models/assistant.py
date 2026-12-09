"""MedSupply AI Assistant and Hybrid RAG request/response Pydantic v2 schemas."""

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator


class ConversationTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=1200)


class SourceCitation(BaseModel):
    source_type: Literal[
        "structured_inventory",
        "structured_prediction",
        "structured_expiry",
        "structured_redistribution",
        "structured_procurement",
        "document_rag",
    ]
    source_name: str
    retrieval_timestamp: str
    data_label: str = "SIMULATED"
    entity_scope: Optional[str] = None
    document_name: Optional[str] = None
    section_title: Optional[str] = None
    chunk_id: Optional[str] = None
    content_hash: Optional[str] = None
    similarity_score: Optional[float] = None


class AssistantChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    facility_id: Optional[str] = None
    medicine_id: Optional[str] = None
    history: list[ConversationTurn] = Field(default_factory=list, max_length=12)

    @field_validator("question")
    @classmethod
    def validate_non_empty_question(cls, val: str) -> str:
        cleaned = val.strip()
        if not cleaned:
            raise ValueError("question must not be empty or whitespace only")
        return cleaned


class AssistantChatResponse(BaseModel):
    request_id: str
    answer: str
    intent: str
    ai_mode: str
    gemini_used: bool
    grounding_status: str
    model: str
    latency_ms: float = Field(..., ge=0.0)
    token_usage: Optional[dict[str, int]] = None
    sources: list[str] = Field(default_factory=list)
    retrieval_mode: str = "structured_only"
    rag_status: str = "not_requested"
    vector_backend: Optional[str] = None
    structured_sources: list[SourceCitation] = Field(default_factory=list)
    document_sources: list[SourceCitation] = Field(default_factory=list)
    retrieval_metrics: Optional[dict[str, Any]] = None
    data_gaps: list[str] = Field(default_factory=list)
    authorized_facility_ids: list[str] = Field(default_factory=list)
    provider_status: Optional[str] = None
    is_simulated: bool = True
    data_label: str = "SIMULATED"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AssistantHealthResponse(BaseModel):
    status: str
    gemini_configured: bool
    model: str
    timeout_seconds: int = Field(..., ge=1)
    max_output_tokens: int = Field(..., ge=64)
    embedding_model: str = "gemini-embedding-001"
    vector_backend: str = "local_vector_cosine_dev"
    rag_indexed_documents: int = 0
    rag_active_chunks: int = 0
    read_only_mode: bool = True
    data_label: str = "SIMULATED"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AssistantSuggestionsResponse(BaseModel):
    role: str
    authorized_facilities_count: int = Field(..., ge=0)
    suggestions: list[str]
    data_label: str = "SIMULATED"


class RagIngestRequest(BaseModel):
    doc_ids: Optional[list[str]] = None
    force_reindex: bool = False


class RagIngestResponse(BaseModel):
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
    ingested_doc_ids: list[str] = Field(default_factory=list)
    skipped_doc_ids: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class RagStatusResponse(BaseModel):
    available: bool
    vector_backend: str
    atlas_vector_search_enabled: bool
    embeddings_configured: bool
    embedding_model: str
    embedding_dimensionality: int
    indexed_documents_count: int
    active_chunks_count: int
    allowlisted_documents: list[str] = Field(default_factory=list)
