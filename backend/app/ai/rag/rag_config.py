"""Configuration and strict allowlist for MedSupply Phase 5B Hybrid RAG."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.exceptions import ValidationDomainError

DOCS_ROOT = Path(__file__).resolve().parents[4] / "docs"

# Strict allowlist mapping doc_id -> (relative path inside docs/, static metadata)
ALLOWED_DOCUMENTS: dict[str, dict[str, Any]] = {
    "doc-intelligence-engine": {
        "relative_path": "INTELLIGENCE_ENGINE.md",
        "doc_name": "INTELLIGENCE_ENGINE.md",
        "category": "intelligence_rules",
        "facility_scope": "global",
    },
    "doc-architecture": {
        "relative_path": "ARCHITECTURE.md",
        "doc_name": "ARCHITECTURE.md",
        "category": "architecture_security",
        "facility_scope": "global",
    },
    "doc-api-design": {
        "relative_path": "API_DESIGN.md",
        "doc_name": "API_DESIGN.md",
        "category": "api_workflows",
        "facility_scope": "global",
    },
    "doc-database-design": {
        "relative_path": "DATABASE_DESIGN.md",
        "doc_name": "DATABASE_DESIGN.md",
        "category": "data_model",
        "facility_scope": "global",
    },
    "doc-development-roadmap": {
        "relative_path": "DEVELOPMENT_ROADMAP.md",
        "doc_name": "DEVELOPMENT_ROADMAP.md",
        "category": "roadmap",
        "facility_scope": "global",
    },
}

_FORBIDDEN_FILENAME_TOKENS = (".env", "secret", "credential", "token", "password", "private", ".key", ".pem")


@dataclass(frozen=True)
class RAGConfig:
    """Validated settings for embedding generation, chunking, and hybrid retrieval."""

    api_key: str
    embedding_model: str
    embedding_dimensionality: int
    timeout_seconds: int
    max_retries: int
    chunk_size_chars: int
    chunk_overlap_chars: int
    top_k: int
    similarity_threshold: float
    vector_backend: str
    atlas_vector_index: str
    mongodb_uri: str

    @property
    def embeddings_configured(self) -> bool:
        key = self.api_key.strip()
        return bool(key and "your_gemini" not in key.lower() and not key.startswith("<"))

    @property
    def is_atlas_uri(self) -> bool:
        return self.mongodb_uri.strip().lower().startswith("mongodb+srv://")

    @property
    def resolved_vector_backend(self) -> str:
        mode = self.vector_backend.strip().lower()
        if mode == "atlas":
            return "atlas_vector_search"
        if mode == "auto" and self.is_atlas_uri:
            return "atlas_vector_search"
        return "local_vector_cosine_dev"

    @classmethod
    def from_settings(cls) -> "RAGConfig":
        s = get_settings()
        if s.rag_chunk_overlap_chars >= s.rag_chunk_size_chars:
            raise ValidationDomainError("RAG_CHUNK_OVERLAP_CHARS must be strictly smaller than RAG_CHUNK_SIZE_CHARS.")
        if not s.gemini_embedding_model.strip():
            raise ValidationDomainError("GEMINI_EMBEDDING_MODEL must not be empty.")
        return cls(
            api_key=s.gemini_api_key,
            embedding_model=s.gemini_embedding_model.strip(),
            embedding_dimensionality=s.gemini_embedding_dimensionality,
            timeout_seconds=s.gemini_timeout_seconds,
            max_retries=s.gemini_max_retries,
            chunk_size_chars=s.rag_chunk_size_chars,
            chunk_overlap_chars=s.rag_chunk_overlap_chars,
            top_k=s.rag_top_k,
            similarity_threshold=s.rag_similarity_threshold,
            vector_backend=s.rag_vector_backend,
            atlas_vector_index=s.rag_atlas_vector_index,
            mongodb_uri=s.mongodb_uri,
        )
