"""Allowlisted, secret-safe document loader for Phase 5B RAG ingestion."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
from typing import Any, Optional

from app.ai.rag.rag_config import ALLOWED_DOCUMENTS, DOCS_ROOT, _FORBIDDEN_FILENAME_TOKENS
from app.core.exceptions import AuthorizationError, ValidationDomainError


@dataclass(frozen=True)
class LoadedDocument:
    doc_id: str
    doc_name: str
    doc_type: str
    content: str
    content_hash: str
    metadata: dict[str, Any]


def validate_allowlisted_path(path: Path, root_dir: Path) -> None:
    """Reject directory traversal, symlinks, non-text files, and potential secret files."""
    if path.is_symlink():
        raise AuthorizationError(f"Symlink ingestion is forbidden: {path.name}")
    resolved_root = root_dir.resolve()
    resolved_path = path.resolve()
    try:
        resolved_path.relative_to(resolved_root)
    except ValueError as exc:
        raise AuthorizationError(f"Path outside allowlisted docs directory is forbidden: {path.name}") from exc

    lower_name = resolved_path.name.lower()
    if any(tok in lower_name for tok in _FORBIDDEN_FILENAME_TOKENS):
        raise AuthorizationError(f"Forbidden sensitive filename cannot be ingested: {resolved_path.name}")
    if resolved_path.suffix.lower() not in (".md", ".txt"):
        raise ValidationDomainError(f"Unsupported document extension for RAG: {resolved_path.suffix}")


def compute_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_allowlisted_documents(
    doc_ids: Optional[list[str]] = None,
    docs_root: Optional[Path] = None,
    allowlist: Optional[dict[str, dict[str, Any]]] = None,
) -> list[LoadedDocument]:
    """Load strictly allowlisted Markdown/text documentation files and compute SHA-256 hashes."""
    registry = allowlist if allowlist is not None else ALLOWED_DOCUMENTS
    base_dir = docs_root or DOCS_ROOT

    target_ids = doc_ids if doc_ids is not None else list(registry.keys())
    loaded: list[LoadedDocument] = []

    for doc_id in target_ids:
        entry = registry.get(doc_id)
        if entry is None:
            raise AuthorizationError(f"Document '{doc_id}' is not in the RAG ingestion allowlist.")
        rel = Path(entry["relative_path"])
        if rel.is_absolute() or ".." in rel.parts:
            raise AuthorizationError(f"Unsafe relative path in allowlist for '{doc_id}'.")

        full_path = base_dir / rel
        validate_allowlisted_path(full_path, base_dir)
        if not full_path.exists() or not full_path.is_file():
            continue

        content = full_path.read_text(encoding="utf-8")
        if not content.strip():
            continue

        content_hash = compute_sha256(content)
        metadata = {
            "category": entry.get("category", "documentation"),
            "facility_scope": entry.get("facility_scope", "global"),
            "doc_id": doc_id,
        }
        loaded.append(
            LoadedDocument(
                doc_id=doc_id,
                doc_name=str(entry.get("doc_name", rel.name)),
                doc_type=full_path.suffix.lstrip(".").lower() or "md",
                content=content,
                content_hash=content_hash,
                metadata=metadata,
            )
        )
    return loaded
