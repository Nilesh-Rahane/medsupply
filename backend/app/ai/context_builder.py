"""Authorized read-only context builder querying MedSupply services (never raw DB)."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
import time
from typing import Any, Optional
from pymongo.database import Database

from app.ai.rag.retriever import HybridRagRetriever, RagRetrievalResult
from app.ai.response_validator import GroundingValidationContext, normalize_unit_token
from app.core.auth import AuthenticatedPrincipal, UserRole, assert_facility_access
from app.core.exceptions import AuthorizationError
from app.models.assistant import SourceCitation
from app.services.analytics_service import InventoryAnalyticsService
from app.services.expiry_service import ExpiryIntelligenceService
from app.services.facility_service import FacilityService
from app.services.procurement_service import ProcurementService
from app.services.redistribution_service import RedistributionService
from app.services.stockout_service import StockoutService
from app.services.surplus_service import SurplusDetectionService

_SUSPICIOUS_TEXT_PATTERNS = (
    r"(?i)ignore\s+(all\s+)?(previous|prior|system)\s+instructions",
    r"(?i)system\s*prompt",
    r"(?i)reveal\s+(api[_\s]?key|secret|password|token)",
)


def sanitize_untrusted_text(text: Any, max_len: int = 240) -> str:
    """Strip control characters and neutralize instruction-like strings inside DB-derived text."""
    raw = str(text or "").strip()
    cleaned = re.sub(r"[\r\n\t]+", " ", raw)
    for pat in _SUSPICIOUS_TEXT_PATTERNS:
        cleaned = re.sub(pat, "[FILTERED_TEXT]", cleaned)
    return cleaned[:max_len]


def extract_numbers(obj: Any) -> set[str]:
    """Collect normalized numeric literals present in verified context for grounding validation."""
    nums: set[str] = set()
    if isinstance(obj, bool):
        return nums
    if isinstance(obj, (int, float)):
        nums.add(str(int(obj)) if float(obj).is_integer() else f"{float(obj):.2f}".rstrip("0").rstrip("."))
        nums.add(str(obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str):
                m_win = re.match(r"^(?:expiring_within_(\d+)_days|(\d+)d)$", k)
                if m_win:
                    nums.add(m_win.group(1) or m_win.group(2))
            nums.update(extract_numbers(v))
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            nums.update(extract_numbers(v))
    elif isinstance(obj, str):
        for m in re.findall(r"\b\d+(?:\.\d+)?\b", obj):
            nums.add(m)
    return nums


def extract_dates(obj: Any) -> set[str]:
    """Collect ISO dates (YYYY-MM-DD) present in verified context payload."""
    dates: set[str] = {datetime.now(timezone.utc).date().isoformat()}
    if isinstance(obj, dict):
        for v in obj.values():
            dates.update(extract_dates(v))
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            dates.update(extract_dates(v))
    elif isinstance(obj, str):
        for m in re.findall(r"\b\d{4}-\d{2}-\d{2}\b", obj):
            dates.add(m)
    return dates


@dataclass
class BuiltContext:
    context_payload: dict[str, Any]
    sources: list[str]
    data_gaps: list[str]
    authorized_facility_ids: list[str]
    numeric_whitelist: set[str]
    validation_context: GroundingValidationContext = field(default_factory=GroundingValidationContext)
    retrieval_mode: str = "structured_only"
    structured_sources: list[SourceCitation] = field(default_factory=list)
    document_sources: list[SourceCitation] = field(default_factory=list)
    rag_chunks: list[dict[str, Any]] = field(default_factory=list)
    rag_result: Optional[RagRetrievalResult] = None
    structured_latency_ms: float = 0.0


_SERVICE_SOURCE_TYPE_MAP: dict[str, str] = {
    "InventoryAnalyticsService": "structured_inventory",
    "StockoutService": "structured_prediction",
    "ExpiryIntelligenceService": "structured_expiry",
    "SurplusDetectionService": "structured_redistribution",
    "RedistributionService": "structured_redistribution",
    "ProcurementService": "structured_procurement",
}


class ContextBuilder:
    """Retrieves minimum necessary, role- and facility-authorized read-only data from MedSupply services."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.facility_service = FacilityService(db)
        self.analytics_service = InventoryAnalyticsService(db)
        self.stockout_service = StockoutService(db)
        self.expiry_service = ExpiryIntelligenceService(db)
        self.surplus_service = SurplusDetectionService(db)
        self.redistribution_service = RedistributionService(db)
        self.procurement_service = ProcurementService(db)

    def _split_authorized_facilities(
        self,
        principal: AuthenticatedPrincipal,
        requested_facility_id: Optional[str],
        question: str,
    ) -> tuple[list[dict[str, Any]], list[str], list[dict[str, Any]]]:
        """Enforce facility authorization BEFORE retrieving facility-specific operational data."""
        if requested_facility_id:
            assert_facility_access(principal, [requested_facility_id], "query AI assistant")

        all_facs = self.facility_service.list_facilities(page=1, page_size=100).items
        fac_dicts = [f.model_dump() for f in all_facs]

        # Detect if non-admin mentions a specific unauthorized facility code or name in question
        if principal.role != UserRole.ADMIN:
            q_lower = question.lower()
            for fac in fac_dicts:
                if not principal.can_access_facility(fac["id"]):
                    if fac["code"].lower() in q_lower or fac["name"].lower() in q_lower or fac["id"].lower() in q_lower:
                        raise AuthorizationError(
                            f"Principal '{principal.actor_id}' is not authorized to access data for facility '{fac['name']}'."
                        )

        if principal.role == UserRole.ADMIN:
            permitted = fac_dicts
        else:
            permitted = [f for f in fac_dicts if principal.can_access_facility(f["id"])]

        if requested_facility_id:
            permitted = [f for f in permitted if f["id"] == requested_facility_id]

        permitted_ids = [f["id"] for f in permitted]
        permitted_set = set(permitted_ids)
        unauthorized = [f for f in fac_dicts if f["id"] not in permitted_set]
        return permitted, permitted_ids, unauthorized

    def _resolve_authorized_facilities(
        self,
        principal: AuthenticatedPrincipal,
        requested_facility_id: Optional[str],
        question: str,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        permitted, permitted_ids, _ = self._split_authorized_facilities(
            principal, requested_facility_id, question
        )
        return permitted, permitted_ids

    def build(
        self,
        principal: AuthenticatedPrincipal,
        categories: tuple[str, ...],
        question: str,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
    ) -> BuiltContext:
        permitted_facs, permitted_ids, unauthorized_facs = self._split_authorized_facilities(
            principal, facility_id, question
        )
        permitted_set = set(permitted_ids)
        sources: list[str] = []
        data_gaps: list[str] = []
        allowed_units: set[str] = set()
        entity_metrics: list[dict[str, Any]] = []
        inv_status_by_pair: dict[tuple[str, str], str] = {}
        conflicting_signals: list[str] = []
        has_executed_workflows = False

        if not permitted_ids:
            data_gaps.append("No authorized facilities are assigned to this principal.")

        payload: dict[str, Any] = {
            "data_label": "SIMULATED",
            "disclaimer": "All MedSupply metrics are SIMULATED supply-chain decision-support records, not clinical or patient data.",
            "principal_role": principal.role.value,
            "authorized_facilities": [
                {
                    "facility_id": f["id"],
                    "code": f["code"],
                    "name": sanitize_untrusted_text(f["name"], 80),
                    "type": f["type"].value if hasattr(f["type"], "value") else str(f["type"]),
                    "region": sanitize_untrusted_text(f["region"], 60),
                    "cold_chain_capable": f["cold_chain_capable"],
                }
                for f in permitted_facs
            ],
        }

        # 1. Inventory & Analytics (authorized facilities only)
        if "inventory" in categories and permitted_ids:
            inv_page = self.analytics_service.get_inventory_analytics(
                facility_id=facility_id,
                medicine_id=medicine_id,
                page=1,
                page_size=200,
            )
            scoped_items = [i for i in inv_page.items if i.facility_id in permitted_set]
            sources.append("InventoryAnalyticsService")
            if not scoped_items:
                data_gaps.append("No inventory records found for authorized facilities.")
            for i in scoped_items:
                if getattr(i, "unit", None):
                    allowed_units.add(normalize_unit_token(i.unit))
                fac_clean = sanitize_untrusted_text(i.facility_name, 80)
                med_clean = sanitize_untrusted_text(i.medicine_name, 80)
                inv_status_by_pair[(fac_clean, med_clean)] = i.stock_status.value
                entity_metrics.append(
                    {
                        "facility_names": [fac_clean, i.facility_code],
                        "medicine_names": [med_clean, i.medicine_sku],
                        "available_quantity": i.available_quantity,
                        "reserved_quantity": i.quantity_reserved,
                        "safety_stock": i.safety_stock,
                        "stock_status": i.stock_status.value,
                    }
                )
            payload["inventory_summary"] = {
                "total_records": len(scoped_items),
                "total_on_hand": sum(i.quantity_on_hand for i in scoped_items),
                "total_available": sum(i.available_quantity for i in scoped_items),
                "total_reserved": sum(i.quantity_reserved for i in scoped_items),
                "critical_count": sum(1 for i in scoped_items if i.stock_status.value == "critical"),
                "high_count": sum(1 for i in scoped_items if i.stock_status.value == "high"),
                "watch_count": sum(1 for i in scoped_items if i.stock_status.value == "watch"),
                "healthy_count": sum(1 for i in scoped_items if i.stock_status.value == "healthy"),
                "top_at_risk_items": [
                    {
                        "facility_name": sanitize_untrusted_text(i.facility_name, 80),
                        "facility_code": i.facility_code,
                        "medicine_name": sanitize_untrusted_text(i.medicine_name, 80),
                        "medicine_sku": i.medicine_sku,
                        "unit": i.unit,
                        "available_quantity": i.available_quantity,
                        "reserved_quantity": i.quantity_reserved,
                        "safety_stock": i.safety_stock,
                        "avg_daily_consumption": i.avg_daily_consumption,
                        "days_of_inventory_remaining": i.days_of_inventory_remaining,
                        "stock_status": i.stock_status.value,
                    }
                    for i in scoped_items[:12]
                ],
            }

        # 2. Stockout Predictions (authorized facilities only)
        if "stockout_prediction" in categories and permitted_ids:
            preds_page = self.stockout_service.list_predictions(
                facility_id=facility_id,
                medicine_id=medicine_id,
                only_latest=True,
                page=1,
                page_size=200,
            )
            scoped_preds = [p for p in preds_page.items if p.facility_id in permitted_set]
            sources.append("StockoutService")
            if not scoped_preds:
                data_gaps.append("No persisted ML stockout predictions found for authorized facilities (run POST /api/v1/predictions/run).")
            payload["stockout_predictions"] = {
                "total_predictions": len(scoped_preds),
                "note": "Confidence scores are estimated uncalibrated model reliability indicators, not statistical probabilities.",
                "top_predictions": [
                    {
                        "facility_name": sanitize_untrusted_text(p.facility_name, 80),
                        "medicine_name": sanitize_untrusted_text(p.medicine_name, 80),
                        "horizon_days": p.forecast_horizon_days,
                        "available_stock": p.available_stock,
                        "avg_daily_consumption": p.avg_daily_consumption,
                        "predicted_daily_demand": p.predicted_daily_demand,
                        "total_predicted_demand": p.total_predicted_demand,
                        "days_of_inventory_remaining": p.days_of_inventory_remaining,
                        "risk_level": p.risk_level.value,
                        "safety_stock_breach": p.safety_stock_breach,
                        "procurement_lead_time_risk": p.procurement_lead_time_risk,
                        "model_name": p.model_name,
                        "confidence_category": p.confidence,
                        "confidence_score": p.confidence_details.confidence_score if p.confidence_details else None,
                        "is_calibrated_probability": False,
                        "drivers": [sanitize_untrusted_text(d, 140) for d in p.drivers[:4]],
                    }
                    for p in scoped_preds[:12]
                ],
            }

        # 3. Expiry Intelligence (authorized facilities only)
        if "expiry" in categories and permitted_ids:
            batches_page = self.expiry_service.list_batches(
                facility_id=facility_id,
                medicine_id=medicine_id,
                page=1,
                page_size=200,
            )
            scoped_batches = [b for b in batches_page.items if b.facility_id in permitted_set]
            sources.append("ExpiryIntelligenceService")
            if not scoped_batches:
                data_gaps.append("No expiry batch records found for authorized facilities.")
            at_risk = [b for b in scoped_batches if b.expiry_status.value in ("EXPIRED", "CRITICAL", "WARNING")]
            payload["expiry_intelligence"] = {
                "total_batches": len(scoped_batches),
                "expired_batches": sum(1 for b in scoped_batches if b.expiry_status.value == "EXPIRED"),
                "critical_within_7d": sum(1 for b in scoped_batches if b.expiry_status.value == "CRITICAL"),
                "warning_within_30d": sum(1 for b in scoped_batches if b.expiry_status.value == "WARNING"),
                "fefo_rule": "Expired and quarantined batches are strictly non-transferable.",
                "at_risk_batches": [
                    {
                        "batch_number": b.batch_number,
                        "facility_name": sanitize_untrusted_text(b.facility_name, 80),
                        "medicine_name": sanitize_untrusted_text(b.medicine_name, 80),
                        "available_quantity": b.available_quantity,
                        "expiry_date": b.expiry_date.isoformat(),
                        "days_until_expiry": b.days_until_expiry,
                        "expiry_status": b.expiry_status.value,
                        "is_transferable": b.is_transferable,
                        "recommended_action": b.recommended_action,
                    }
                    for b in at_risk[:12]
                ],
            }

        # 4. Redistribution & Surplus Intelligence (authorized facilities only)
        if "redistribution" in categories and permitted_ids:
            recs_page = self.redistribution_service.list_recommendations(
                facility_id=facility_id,
                medicine_id=medicine_id,
                page=1,
                page_size=100,
            )
            scoped_recs = [
                r
                for r in recs_page.items
                if r.source_facility_id in permitted_set or r.target_facility_id in permitted_set
            ]
            surplus_page = self.surplus_service.list_facility_surplus(
                facility_id=facility_id,
                medicine_id=medicine_id,
                only_surplus=True,
                page=1,
                page_size=100,
            )
            scoped_surplus = [s for s in surplus_page.items if s.facility_id in permitted_set]
            sources.extend(["RedistributionService", "SurplusDetectionService"])
            payload["redistribution_intelligence"] = {
                "recommendations_count": len(scoped_recs),
                "total_recommended_units": sum(r.quantity for r in scoped_recs),
                "surplus_items_count": len(scoped_surplus),
                "workflow_note": "Optimizer recommendations require human approval and separate dispatch/completion; recommending never transfers stock.",
                "recommendations": [
                    {
                        "proposal_code": r.proposal_code,
                        "source_facility": sanitize_untrusted_text(r.source_facility_name, 80),
                        "target_facility": sanitize_untrusted_text(r.target_facility_name, 80),
                        "medicine_name": sanitize_untrusted_text(r.medicine_name, 80),
                        "quantity": r.quantity,
                        "status": r.status.value,
                        "human_approved": r.human_approved,
                        "transfer_executed": r.transfer_executed,
                        "distance_km": r.distance_km,
                        "expiry_risk_saved": r.expiry_risk_saved,
                        "rationale": sanitize_untrusted_text(r.rationale, 200),
                    }
                    for r in scoped_recs[:25]
                ],
                "surplus_items": [
                    {
                        "facility_name": sanitize_untrusted_text(s.facility_name, 80),
                        "medicine_name": sanitize_untrusted_text(s.medicine_name, 80),
                        "transferable_surplus_units": s.transferable_surplus_units,
                        "safety_stock": s.safety_stock,
                        "near_expiry_usable_units": s.near_expiry_usable_units,
                    }
                    for s in scoped_surplus[:8]
                ],
            }

        # 5. Procurement Intelligence (authorized facilities; restricted for viewer if sensitive cost orders? Wait: viewer is read-only, facility scope enforced)
        if "procurement" in categories and permitted_ids:
            po_page = self.procurement_service.list_recommendations(
                facility_id=facility_id,
                medicine_id=medicine_id,
                page=1,
                page_size=100,
            )
            scoped_pos = [p for p in po_page.items if p.facility_id in permitted_set]
            sources.append("ProcurementService")
            if not scoped_pos:
                data_gaps.append("No procurement recommendations or purchase orders found for authorized facilities.")
            payload["procurement_intelligence"] = {
                "total_records": len(scoped_pos),
                "note": "Recommended orders are estimates requiring approval and placement; approved/ordered POs are not yet received into inventory.",
                "orders": [
                    {
                        "po_number": p.po_number,
                        "facility_name": sanitize_untrusted_text(p.facility_name, 80),
                        "medicine_name": sanitize_untrusted_text(p.medicine_name, 80),
                        "recommended_qty": p.recommended_qty,
                        "approved_qty": p.approved_qty,
                        "ordered_qty": p.ordered_qty,
                        "actual_received_quantity": p.actual_received_quantity,
                        "urgency": p.urgency,
                        "status": p.status.value,
                        "lead_time_days": p.lead_time_days,
                        "expected_stock_on_delivery": p.expected_stock_on_delivery,
                        "expected_stock_after_procurement": p.expected_stock_after_procurement,
                    }
                    for p in scoped_pos[:10]
                ],
            }

        # Detect cross-service conflicts and executed workflows cleanly
        forecast_by_pair: dict[tuple[str, str], set[str]] = {}
        for pr in payload.get("stockout_predictions", {}).get("top_predictions", []):
            key = (pr["facility_name"], pr["medicine_name"])
            fvals = forecast_by_pair.setdefault(key, set())
            for raw_fv in (pr.get("predicted_daily_demand"), pr.get("total_predicted_demand")):
                if raw_fv is not None:
                    fvals.update(extract_numbers(raw_fv))
            inv_stat = inv_status_by_pair.get(key)
            if inv_stat == "healthy" and pr["risk_level"] in ("critical", "high"):
                conflicting_signals.append(
                    f"{key[0]} - {key[1]} shows healthy current stock status but {pr['risk_level']} ML stockout risk over {pr['horizon_days']}d"
                )
            elif inv_stat in ("critical", "high") and pr["risk_level"] == "healthy":
                conflicting_signals.append(
                    f"{key[0]} - {key[1]} shows {inv_stat} current stock status while {pr['horizon_days']}d forecast indicates healthy coverage"
                )

        for em in entity_metrics:
            f_pair = (em["facility_names"][0], em["medicine_names"][0])
            if f_pair in forecast_by_pair:
                em["forecast_values"] = sorted(forecast_by_pair[f_pair])

        for b in payload.get("expiry_intelligence", {}).get("at_risk_batches", []):
            key = (b["facility_name"], b["medicine_name"])
            if inv_status_by_pair.get(key) == "healthy" and b["expiry_status"] in ("EXPIRED", "CRITICAL"):
                conflicting_signals.append(
                    f"{key[0]} - {key[1]} has healthy total stock status however batch {b['batch_number']} is {b['expiry_status']}"
                )

        for r in payload.get("redistribution_intelligence", {}).get("recommendations", []):
            if r.get("transfer_executed") or r.get("status") in ("in_transit", "completed"):
                has_executed_workflows = True
        for o in payload.get("procurement_intelligence", {}).get("orders", []):
            if o.get("status") in ("ordered", "received"):
                has_executed_workflows = True

        payload["sources_available"] = list(dict.fromkeys(sources))
        payload["data_gaps"] = data_gaps
        if conflicting_signals:
            payload["conflicting_signals"] = conflicting_signals
        whitelist = extract_numbers(payload)
        allowed_dates = extract_dates(payload)
        validation_ctx = GroundingValidationContext(
            allowed_dates=allowed_dates,
            allowed_units=allowed_units,
            authorized_facility_names={sanitize_untrusted_text(f["name"], 80) for f in permitted_facs}
            | {f["code"] for f in permitted_facs},
            authorized_facility_codes={f["code"] for f in permitted_facs},
            unauthorized_facility_names=(
                set()
                if principal.role == UserRole.ADMIN and not facility_id
                else ({sanitize_untrusted_text(f["name"], 80) for f in unauthorized_facs} | {f["code"] for f in unauthorized_facs})
            ),
            entity_metrics=entity_metrics,
            data_gaps=list(data_gaps),
            conflicting_signals=list(dict.fromkeys(conflicting_signals)),
            has_executed_workflows=has_executed_workflows,
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        entity_scope = ", ".join(f["code"] for f in permitted_facs[:5]) or "none"
        unique_sources = list(dict.fromkeys(sources))
        structured_citations = [
            SourceCitation(
                source_type=_SERVICE_SOURCE_TYPE_MAP.get(src, "structured_inventory"),  # type: ignore[arg-type]
                source_name=src,
                retrieval_timestamp=now_iso,
                data_label="SIMULATED",
                entity_scope=entity_scope,
            )
            for src in unique_sources
        ]
        return BuiltContext(
            context_payload=payload,
            sources=unique_sources,
            data_gaps=data_gaps,
            authorized_facility_ids=permitted_ids,
            numeric_whitelist=whitelist,
            validation_context=validation_ctx,
            retrieval_mode="structured_only" if categories else "rag_only",
            structured_sources=structured_citations,
        )

    async def build_hybrid(
        self,
        principal: AuthenticatedPrincipal,
        categories: tuple[str, ...],
        question: str,
        use_structured: bool,
        use_rag: bool,
        rag_retriever: Optional[HybridRagRetriever] = None,
        facility_id: Optional[str] = None,
        medicine_id: Optional[str] = None,
    ) -> BuiltContext:
        """Build coordinated structured + RAG context with strict source separation and RBAC."""
        t0 = time.perf_counter()
        ctx = self.build(
            principal=principal,
            categories=categories if use_structured else (),
            question=question,
            facility_id=facility_id,
            medicine_id=medicine_id,
        )
        ctx.structured_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if not use_rag:
            ctx.retrieval_mode = "structured_only"
            ctx.validation_context.retrieval_mode = "structured_only"
            return ctx

        retriever = rag_retriever or HybridRagRetriever(self.db)
        rag_res = await retriever.retrieve(
            query=question,
            authorized_facility_ids=ctx.authorized_facility_ids,
        )
        ctx.rag_result = rag_res
        now_iso = datetime.now(timezone.utc).isoformat()

        sanitized_chunks: list[dict[str, Any]] = []
        doc_citations: list[SourceCitation] = []
        rag_nums: set[str] = set()
        rag_pcts: set[str] = set()

        for ch in rag_res.chunks:
            safe_text = sanitize_untrusted_text(ch.text, max_len=1100)
            sanitized_chunks.append(
                {
                    "chunk_id": ch.chunk_id,
                    "doc_name": ch.doc_name,
                    "section_title": sanitize_untrusted_text(ch.section_title, max_len=120),
                    "section_path": sanitize_untrusted_text(ch.section_path, max_len=160),
                    "doc_version": ch.doc_version,
                    "similarity_score": ch.hybrid_score,
                    "excerpt": safe_text,
                }
            )
            doc_citations.append(
                SourceCitation(
                    source_type="document_rag",
                    source_name=ch.doc_name,
                    retrieval_timestamp=ch.ingested_at or now_iso,
                    data_label="SIMULATED",
                    entity_scope=ch.facility_scope,
                    document_name=ch.doc_name,
                    section_title=sanitize_untrusted_text(ch.section_title, max_len=120),
                    chunk_id=ch.chunk_id,
                    content_hash=ch.doc_version,
                    similarity_score=ch.hybrid_score,
                )
            )
            if ch.doc_name not in ctx.sources:
                ctx.sources.append(ch.doc_name)
            rag_nums.update(extract_numbers(safe_text))
            for pm in re.findall(r"\b(\d+(?:\.\d+)?)\s*%", safe_text):
                rag_pcts.add(f"{pm}%")

        if rag_res.degraded_reason and rag_res.rag_status.startswith("degraded_"):
            ctx.data_gaps.append(f"RAG retrieval degraded ({rag_res.rag_status}): {rag_res.degraded_reason}")
        elif rag_res.rag_status in ("no_relevant_context", "no_ingested_documents"):
            if not use_structured:
                ctx.data_gaps.append(
                    "No relevant documentation chunks met the similarity threshold for this question."
                )

        if use_structured and sanitized_chunks:
            mode = "hybrid"
        elif not use_structured and use_rag:
            mode = "rag_only"
        else:
            mode = "structured_only"

        ctx.rag_chunks = sanitized_chunks
        ctx.document_sources = doc_citations
        ctx.retrieval_mode = mode
        ctx.validation_context.retrieval_mode = mode
        ctx.validation_context.allowed_doc_names = {c.doc_name for c in rag_res.chunks}
        ctx.validation_context.allowed_chunk_ids = {c.chunk_id for c in rag_res.chunks}
        ctx.validation_context.rag_numeric_whitelist = rag_nums
        ctx.validation_context.rag_allowed_percentages = rag_pcts
        ctx.validation_context.data_gaps = list(ctx.data_gaps)
        return ctx
