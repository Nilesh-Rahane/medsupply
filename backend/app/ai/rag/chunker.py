"""Structure-aware Markdown chunker with configurable size, overlap, and hash deduplication."""

from dataclasses import dataclass
from typing import Any

from app.ai.rag.document_loader import LoadedDocument, compute_sha256
from app.ai.rag.document_parser import ParsedSection, parse_markdown_sections


@dataclass(frozen=True)
class DocumentChunk:
    chunk_id: str
    doc_id: str
    doc_name: str
    section_title: str
    section_path: str
    text: str
    content_hash: str
    doc_version: str
    chunk_index: int
    metadata: dict[str, Any]
    facility_scope: str = "global"


def _split_section_text(section_text: str, chunk_size: int, overlap: int) -> list[str]:
    """Split oversized sections along paragraph boundaries with bounded character overlap."""
    text = section_text.strip()
    if len(text) <= chunk_size:
        return [text] if text else []

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > chunk_size:
            if current:
                chunks.append(current)
                current = ""
            start = 0
            step = max(1, chunk_size - overlap)
            while start < len(para):
                slice_text = para[start : start + chunk_size].strip()
                if slice_text:
                    chunks.append(slice_text)
                if start + chunk_size >= len(para):
                    break
                start += step
            continue

        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            chunks.append(current)
            tail = current[-overlap:] if overlap > 0 and len(current) > overlap else ""
            current = f"{tail}\n\n{para}".strip() if tail and len(tail) + len(para) + 2 <= chunk_size else para

    if current:
        chunks.append(current)
    return chunks


def chunk_document(
    document: LoadedDocument,
    chunk_size_chars: int = 900,
    chunk_overlap_chars: int = 150,
) -> list[DocumentChunk]:
    """Split a LoadedDocument into deduplicated section-preserving chunks."""
    sections: list[ParsedSection] = parse_markdown_sections(document.content, document.doc_name)
    doc_version = document.content_hash[:12]
    facility_scope = str(document.metadata.get("facility_scope", "global"))
    seen_hashes: set[str] = set()
    output: list[DocumentChunk] = []
    idx = 0

    for sec in sections:
        pieces = _split_section_text(sec.body, chunk_size_chars, chunk_overlap_chars)
        for piece in pieces:
            contextual_text = f"[{document.doc_name} | {sec.section_path}]\n{piece}"
            chunk_hash = compute_sha256(contextual_text)
            if chunk_hash in seen_hashes:
                continue
            seen_hashes.add(chunk_hash)
            chunk_id = f"{document.doc_id}::{doc_version}::{idx}"
            output.append(
                DocumentChunk(
                    chunk_id=chunk_id,
                    doc_id=document.doc_id,
                    doc_name=document.doc_name,
                    section_title=sec.section_title,
                    section_path=sec.section_path,
                    text=contextual_text,
                    content_hash=chunk_hash,
                    doc_version=doc_version,
                    chunk_index=idx,
                    metadata={
                        **document.metadata,
                        "doc_type": document.doc_type,
                        "doc_version": doc_version,
                    },
                    facility_scope=facility_scope,
                )
            )
            idx += 1
    return output
