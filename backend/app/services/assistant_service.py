"""Read-only, data-grounded MedSupply AI Assistant service with rate limiting and fallback."""

from collections import defaultdict, deque
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Optional
import uuid
from pymongo.database import Database

from app.ai.config import AIConfig
from app.ai.context_builder import BuiltContext, ContextBuilder
from app.ai.gemini_client import GeminiClient
from app.ai.intent_classifier import AssistantIntent, classify_question
from app.ai.prompts import build_grounded_prompt
from app.ai.rag.ingestion_service import RagIngestionService
from app.ai.rag.rag_config import RAGConfig
from app.ai.rag.retriever import HybridRagRetriever
from app.ai.response_validator import validate_gemini_response
from app.core.auth import AuthenticatedPrincipal, UserRole
from app.core.exceptions import RateLimitError, ValidationDomainError
from app.core.rate_limiter import get_rate_limiter, reset_rate_limiter_cache
from app.models.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantHealthResponse,
    AssistantSuggestionsResponse,
    RagIngestRequest,
    RagIngestResponse,
    RagStatusResponse,
)

logger = logging.getLogger(__name__)


class SlidingWindowRateLimiter:
    """Thread-safe per-actor sliding-window rate limiter for AI assistant endpoints."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_record(self, actor_id: str, max_requests: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets[actor_id]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= max_requests:
                raise RateLimitError(
                    f"AI assistant rate limit exceeded ({max_requests} requests per {window_seconds}s)."
                )
            q.append(now)

    def clear(self) -> None:
        with self._lock:
            self._buckets.clear()


_RATE_LIMITER = SlidingWindowRateLimiter()


def _build_deterministic_summary(ctx: BuiltContext, intent: AssistantIntent) -> str:
    """Generate a concise, verified fallback summary directly from authorized service data."""
    p = ctx.context_payload
    parts: list[str] = ["[SIMULATED DATA SUMMARY — Read-Only Advisory]"]

    inv = p.get("inventory_summary")
    if inv:
        parts.append(
            f"Inventory: {inv['total_records']} records across {len(p.get('authorized_facilities', []))} authorized facilities "
            f"(Available: {inv['total_available']} units, Reserved: {inv['total_reserved']} units; "
            f"Critical: {inv['critical_count']}, High: {inv['high_count']}, Watch: {inv['watch_count']}, Healthy: {inv['healthy_count']})."
        )
        top_items = inv.get("top_at_risk_items", [])[:3]
        if top_items:
            lines = "; ".join(
                f"{it['facility_name']} - {it['medicine_name']}: {it['available_quantity']} avail ({it['stock_status']}, days={it['days_of_inventory_remaining']})"
                for it in top_items
            )
            parts.append(f"Lowest/at-risk stock: {lines}.")

    preds = p.get("stockout_predictions")
    if preds:
        top_p = preds.get("top_predictions", [])[:3]
        if top_p:
            lines = "; ".join(
                f"{pr['facility_name']} - {pr['medicine_name']} ({pr['horizon_days']}d): "
                f"risk={pr['risk_level']}, est_days={pr['days_of_inventory_remaining']}, "
                f"pred_daily={pr['predicted_daily_demand']}, confidence={pr['confidence_category']} (uncalibrated)"
                for pr in top_p
            )
            parts.append(f"ML Stockout Forecasts: {lines}.")
        else:
            parts.append("ML Stockout Forecasts: No persisted predictions found yet.")

    exp = p.get("expiry_intelligence")
    if exp:
        parts.append(
            f"Expiry: {exp['expired_batches']} expired batches (non-transferable), "
            f"{exp['critical_within_7d']} critical (<=7d), {exp['warning_within_30d']} warning (<=30d)."
        )
        top_b = exp.get("at_risk_batches", [])[:3]
        if top_b:
            lines = "; ".join(
                f"{b['batch_number']} ({b['medicine_name']} at {b['facility_name']}): {b['available_quantity']} avail, "
                f"expires {b['expiry_date']} ({b['expiry_status']}, transferable={b['is_transferable']})"
                for b in top_b
            )
            parts.append(f"Priority FEFO batches: {lines}.")

    red = p.get("redistribution_intelligence")
    if red:
        parts.append(
            f"Redistribution: {red['recommendations_count']} proposals (pending human approval/execution) "
            f"and {red['surplus_items_count']} surplus facility items."
        )
        top_r = red.get("recommendations", [])[:2]
        if top_r:
            lines = "; ".join(
                f"{r['proposal_code']}: {r['quantity']} {r['medicine_name']} from {r['source_facility']} to {r['target_facility']} (status={r['status']})"
                for r in top_r
            )
            parts.append(f"Top proposals: {lines}.")

    proc = p.get("procurement_intelligence")
    if proc:
        parts.append(f"Procurement: {proc['total_records']} recommendation/order records.")
        top_o = proc.get("orders", [])[:3]
        if top_o:
            lines = "; ".join(
                f"{o['po_number']}: {o['recommended_qty']} {o['medicine_name']} for {o['facility_name']} "
                f"(urgency={o['urgency']}, status={o['status']}, lead_time={o['lead_time_days']}d)"
                for o in top_o
            )
            parts.append(f"Top procurement items: {lines}.")

    if ctx.rag_chunks:
        doc_lines = "; ".join(
            f"{ch['doc_name']} ({ch['section_title']}, chunk={ch['chunk_id']}): {ch['excerpt'][:220]}"
            for ch in ctx.rag_chunks[:3]
        )
        parts.append(f"Documentation references: {doc_lines}.")
    elif ctx.rag_result is not None and ctx.rag_result.degraded_reason:
        parts.append(f"Documentation RAG status ({ctx.rag_result.rag_status}): {ctx.rag_result.degraded_reason}")

    if ctx.data_gaps:
        parts.append(f"Missing/unavailable data: {' '.join(ctx.data_gaps)}")
    if ctx.validation_context.conflicting_signals:
        parts.append(f"Cross-service conflict note: {'; '.join(ctx.validation_context.conflicting_signals)}.")
    if ctx.sources:
        parts.append(f"Verified sources: {', '.join(ctx.sources)}.")
    return "\n".join(parts)


class AssistantService:
    """Orchestrates intent detection, RBAC hybrid retrieval, Gemini inference, and grounding validation."""

    def __init__(
        self,
        db: Database,
        gemini_client: Optional[GeminiClient] = None,
        config: Optional[AIConfig] = None,
        rag_retriever: Optional[HybridRagRetriever] = None,
        rag_ingestion_service: Optional[RagIngestionService] = None,
        rag_config: Optional[RAGConfig] = None,
    ) -> None:
        self.db = db
        self.config = config or AIConfig.from_settings()
        self.rag_config = rag_config or RAGConfig.from_settings()
        self.gemini_client = gemini_client or GeminiClient(self.config)
        self.context_builder = ContextBuilder(db)
        self.rag_retriever = rag_retriever or HybridRagRetriever(db, config=self.rag_config)
        self.rag_ingestion_service = rag_ingestion_service or RagIngestionService(db, config=self.rag_config)

    def get_health(self) -> AssistantHealthResponse:
        """Return safe configuration & RAG index status without making any paid Gemini API request."""
        rag_docs = 0
        rag_chunks = 0
        try:
            rag_stat = self.rag_ingestion_service.get_status()
            rag_docs = int(rag_stat.get("indexed_documents_count", 0))
            rag_chunks = int(rag_stat.get("active_chunks_count", 0))
        except Exception:
            pass
        return AssistantHealthResponse(
            status="ok" if self.config.is_configured else "degraded_fallback_only",
            gemini_configured=self.config.is_configured,
            model=self.config.model,
            timeout_seconds=self.config.timeout_seconds,
            max_output_tokens=self.config.max_output_tokens,
            embedding_model=self.rag_config.embedding_model,
            vector_backend=self.rag_config.resolved_vector_backend,
            rag_indexed_documents=rag_docs,
            rag_active_chunks=rag_chunks,
            read_only_mode=True,
        )

    def get_rag_status(self) -> RagStatusResponse:
        return RagStatusResponse(**self.rag_ingestion_service.get_status())

    async def ingest_rag_documents(self, req: RagIngestRequest) -> RagIngestResponse:
        report = await self.rag_ingestion_service.ingest_allowlisted(
            doc_ids=req.doc_ids,
            force_reindex=req.force_reindex,
        )
        return RagIngestResponse(**report.__dict__)

    def get_suggestions(self, principal: AuthenticatedPrincipal) -> AssistantSuggestionsResponse:
        """Return role- and facility-relevant read-only example questions."""
        _, permitted_ids = self.context_builder._resolve_authorized_facilities(principal, None, "")
        suggestions = [
            "Which medicines are at critical stock levels?",
            "Explain the highest stockout risks and 7/14/30-day forecasts.",
            "Which medicines have expiry risks and which near-expiry batches follow FEFO?",
            "Summarize redistribution opportunities and why expired stock is excluded.",
            "Explain the urgent procurement recommendations and expected post-lead-time stock.",
        ]
        if principal.role == UserRole.ADMIN or len(permitted_ids) > 1:
            suggestions.append("Compare inventory risks across my authorized facilities.")
        elif len(permitted_ids) == 1:
            suggestions.append("Summarize daily inventory, expiry, and procurement risks for my facility.")

        return AssistantSuggestionsResponse(
            role=principal.role.value,
            authorized_facilities_count=len(permitted_ids),
            suggestions=suggestions,
        )

    async def chat(
        self,
        request: AssistantChatRequest,
        principal: AuthenticatedPrincipal,
    ) -> AssistantChatResponse:
        request_id = f"AI-{uuid.uuid4().hex[:12]}"
        start = time.perf_counter()

        # 1. Abuse control & length guard
        get_rate_limiter().check(
            "ai_assistant",
            principal.actor_id,
            self.config.rate_limit_requests,
            self.config.rate_limit_window_seconds,
        )
        if len(request.question) > self.config.max_question_chars:
            raise ValidationDomainError(
                f"Question exceeds maximum length ({self.config.max_question_chars} characters)."
            )

        # 2. Intent classification & injection / restricted-action guard
        intent_res = classify_question(request.question)
        if intent_res.intent in (AssistantIntent.PROMPT_INJECTION, AssistantIntent.RESTRICTED_ACTION):
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            logger.info(
                "Blocked restricted/injection assistant query",
                extra={"extra_data": {"request_id": request_id, "intent": intent_res.intent.value, "role": principal.role.value}},
            )
            return AssistantChatResponse(
                request_id=request_id,
                answer=intent_res.safety_reason or "Request blocked by MedSupply read-only policy.",
                intent=intent_res.intent.value,
                ai_mode="policy_refusal",
                gemini_used=False,
                grounding_status="policy_enforced",
                model=self.config.model,
                latency_ms=latency_ms,
                sources=[],
                data_gaps=[],
                authorized_facility_ids=[],
            )

        # 3. Authorized read-only hybrid context retrieval (RBAC checked BEFORE data/RAG retrieval)
        ctx = await self.context_builder.build_hybrid(
            principal=principal,
            categories=intent_res.categories,
            question=request.question,
            use_structured=intent_res.use_structured,
            use_rag=intent_res.use_rag,
            rag_retriever=self.rag_retriever,
            facility_id=request.facility_id,
            medicine_id=request.medicine_id,
        )
        deterministic_answer = _build_deterministic_summary(ctx, intent_res.intent)

        rag_status = ctx.rag_result.rag_status if ctx.rag_result is not None else "not_requested"
        vector_backend = ctx.rag_result.vector_backend if ctx.rag_result is not None else self.rag_config.resolved_vector_backend
        retrieval_metrics = {
            "structured_latency_ms": ctx.structured_latency_ms,
            "embedding_latency_ms": ctx.rag_result.embedding_latency_ms if ctx.rag_result else 0.0,
            "vector_latency_ms": ctx.rag_result.retrieval_latency_ms if ctx.rag_result else 0.0,
            "structured_source_count": len(ctx.structured_sources),
            "document_source_count": len(ctx.document_sources),
            "rag_candidates_evaluated": ctx.rag_result.candidates_evaluated if ctx.rag_result else 0,
        }

        # 4. Call Gemini with bounded history, structured facts, and delimited RAG chunks
        bounded_history = [t.model_dump() for t in request.history[-self.config.max_history_turns :]]
        prompt = build_grounded_prompt(
            question=request.question,
            context_payload=ctx.context_payload,
            history=bounded_history,
            rag_chunks=ctx.rag_chunks,
        )
        gemini_res = await self.gemini_client.generate_grounded_response(prompt=prompt, request_id=request_id)
        total_latency = round((time.perf_counter() - start) * 1000.0, 2)
        retrieval_metrics["gemini_latency_ms"] = gemini_res.latency_ms

        if not gemini_res.ok:
            return AssistantChatResponse(
                request_id=request_id,
                answer=deterministic_answer,
                intent=intent_res.intent.value,
                ai_mode="deterministic_fallback",
                gemini_used=False,
                grounding_status="deterministic_fallback",
                model=self.config.model,
                latency_ms=total_latency,
                token_usage=None,
                sources=ctx.sources,
                retrieval_mode=ctx.retrieval_mode,
                rag_status=rag_status,
                vector_backend=vector_backend,
                structured_sources=ctx.structured_sources,
                document_sources=ctx.document_sources,
                retrieval_metrics=retrieval_metrics,
                data_gaps=ctx.data_gaps,
                authorized_facility_ids=ctx.authorized_facility_ids,
                provider_status=gemini_res.error_code,
            )

        # 5. Validate grounding, numeric claims, citations, and secret safety
        validated = validate_gemini_response(
            raw_text=gemini_res.text,
            numeric_whitelist=ctx.numeric_whitelist,
            deterministic_fallback=deterministic_answer,
            config=self.config,
            validation_context=ctx.validation_context,
        )
        return AssistantChatResponse(
            request_id=request_id,
            answer=validated.answer,
            intent=intent_res.intent.value,
            ai_mode="gemini_grounded" if validated.grounding_status == "grounded" else "deterministic_fallback",
            gemini_used=True,
            grounding_status=validated.grounding_status,
            model=gemini_res.model,
            latency_ms=total_latency,
            token_usage=gemini_res.token_usage,
            sources=ctx.sources,
            retrieval_mode=ctx.retrieval_mode,
            rag_status=rag_status,
            vector_backend=vector_backend,
            structured_sources=ctx.structured_sources,
            document_sources=ctx.document_sources,
            retrieval_metrics=retrieval_metrics,
            data_gaps=ctx.data_gaps,
            authorized_facility_ids=ctx.authorized_facility_ids,
            provider_status="ok",
        )
