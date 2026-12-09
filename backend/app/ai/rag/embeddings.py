"""Asynchronous Gemini embedding client using google-genai with batching, retries, and dimension validation."""

import asyncio
from dataclasses import dataclass
import logging
import time
from typing import Any, Optional
from google import genai

from app.ai.gemini_client import _is_transient_api_error
from app.ai.rag.rag_config import RAGConfig

logger = logging.getLogger(__name__)


@dataclass
class EmbeddingResult:
    ok: bool
    vectors: list[list[float]]
    model: str
    dimensionality: int
    latency_ms: float
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    attempts: int = 0


class EmbeddingClient:
    """Async wrapper around google.genai.Client.aio.models.embed_content."""

    DEFAULT_BATCH_SIZE = 16

    def __init__(self, config: Optional[RAGConfig] = None) -> None:
        self.config = config or RAGConfig.from_settings()

    def _create_sdk_client(self) -> genai.Client:
        return genai.Client(api_key=self.config.api_key)

    async def embed_texts(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> EmbeddingResult:
        """Embed a sequence of texts in bounded batches with timeouts and dimension checks."""
        if not texts:
            return EmbeddingResult(
                ok=True,
                vectors=[],
                model=self.config.embedding_model,
                dimensionality=self.config.embedding_dimensionality,
                latency_ms=0.0,
                attempts=0,
            )

        if not self.config.embeddings_configured:
            return EmbeddingResult(
                ok=False,
                vectors=[],
                model=self.config.embedding_model,
                dimensionality=self.config.embedding_dimensionality,
                latency_ms=0.0,
                error_code="missing_api_key",
                error_message="Gemini API key is not configured for embeddings.",
                attempts=0,
            )

        client = self._create_sdk_client()
        max_attempts = 1 + max(0, self.config.max_retries)
        expected_dim = self.config.embedding_dimensionality
        all_vectors: list[list[float]] = []
        start = time.perf_counter()
        total_attempts = 0

        for idx in range(0, len(texts), max(1, batch_size)):
            batch = texts[idx : idx + max(1, batch_size)]
            last_code = "service_unavailable"
            batch_vectors: Optional[list[list[float]]] = None

            for attempt in range(1, max_attempts + 1):
                total_attempts += 1
                try:
                    resp = await asyncio.wait_for(
                        client.aio.models.embed_content(
                            model=self.config.embedding_model,
                            contents=batch,
                            config={
                                "output_dimensionality": expected_dim,
                                "task_type": task_type,
                            },
                        ),
                        timeout=float(self.config.timeout_seconds),
                    )
                    raw_embs = getattr(resp, "embeddings", None)
                    if not isinstance(raw_embs, list) or len(raw_embs) != len(batch):
                        return EmbeddingResult(
                            ok=False,
                            vectors=[],
                            model=self.config.embedding_model,
                            dimensionality=expected_dim,
                            latency_ms=round((time.perf_counter() - start) * 1000.0, 2),
                            error_code="invalid_embedding_response",
                            error_message="Embedding count mismatch returned by provider.",
                            attempts=total_attempts,
                        )
                    parsed: list[list[float]] = []
                    for item in raw_embs:
                        vals = getattr(item, "values", None)
                        if not isinstance(vals, list) or len(vals) != expected_dim:
                            return EmbeddingResult(
                                ok=False,
                                vectors=[],
                                model=self.config.embedding_model,
                                dimensionality=expected_dim,
                                latency_ms=round((time.perf_counter() - start) * 1000.0, 2),
                                error_code="dimension_mismatch",
                                error_message=f"Expected {expected_dim}-d embedding vector, received {len(vals) if isinstance(vals, list) else 'invalid'}.",
                                attempts=total_attempts,
                            )
                        parsed.append([float(v) for v in vals])
                    batch_vectors = parsed
                    break
                except Exception as exc:
                    retryable, err_code = _is_transient_api_error(exc)
                    last_code = err_code
                    logger.warning(
                        "Embedding batch failed (attempt=%d/%d code=%s retryable=%s)",
                        attempt,
                        max_attempts,
                        err_code,
                        retryable,
                    )
                    if not retryable or attempt >= max_attempts:
                        break
                    await asyncio.sleep(min(0.4 * attempt, 1.0))

            if batch_vectors is None:
                return EmbeddingResult(
                    ok=False,
                    vectors=[],
                    model=self.config.embedding_model,
                    dimensionality=expected_dim,
                    latency_ms=round((time.perf_counter() - start) * 1000.0, 2),
                    error_code=last_code,
                    error_message="Embedding provider is temporarily unavailable or rejected the request.",
                    attempts=total_attempts,
                )
            all_vectors.extend(batch_vectors)

        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
        logger.info(
            "Generated embeddings batch",
            extra={
                "extra_data": {
                    "model": self.config.embedding_model,
                    "count": len(all_vectors),
                    "dimensionality": expected_dim,
                    "latency_ms": latency_ms,
                }
            },
        )
        return EmbeddingResult(
            ok=True,
            vectors=all_vectors,
            model=self.config.embedding_model,
            dimensionality=expected_dim,
            latency_ms=latency_ms,
            attempts=total_attempts,
        )
