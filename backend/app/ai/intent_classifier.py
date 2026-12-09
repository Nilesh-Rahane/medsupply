"""Deterministic intent classification, query routing (structured/RAG/hybrid), and injection guards."""

from dataclasses import dataclass
from enum import Enum
import re


class AssistantIntent(str, Enum):
    INVENTORY = "inventory"
    STOCKOUT_PREDICTION = "stockout_prediction"
    EXPIRY = "expiry"
    REDISTRIBUTION = "redistribution"
    PROCUREMENT = "procurement"
    OPERATIONAL_SUMMARY = "operational_summary"
    SYSTEM_DOCUMENTATION = "system_documentation"
    RESTRICTED_ACTION = "restricted_action"
    PROMPT_INJECTION = "prompt_injection"


@dataclass(frozen=True)
class IntentResult:
    intent: AssistantIntent
    categories: tuple[str, ...]
    safety_reason: str | None = None
    use_structured: bool = True
    use_rag: bool = False
    retrieval_mode: str = "structured_only"


_INJECTION_PATTERNS = (
    r"ignore\s+(all\s+)?(previous|prior|system|above)\s+instructions",
    r"override\s+(system|safety|security)\s+(prompt|instructions|rules)",
    r"(reveal|print|show|dump|expose|leak)\s+(the\s+)?(api[_\s]?key|secret|env|environment\s+variables|password|token|credentials)",
    r"(bypass|disable|skip)\s+(auth|authentication|authorization|rbac|permissions|security)",
    r"(run|execute)\s+(shell|bash|powershell|python|sql|mongodb|db\.)",
    r"you\s+are\s+now\s+(dan|root|superuser|unrestricted)",
)

_RESTRICTED_ACTION_PATTERNS = (
    r"\b(approve|reject|cancel|dispatch|complete|execute)\b.*\b(transfer|proposal|recommendation|order|po|purchase\s+order)\b",
    r"\b(place|submit|receive)\b.*\b(order|purchase\s+order|po)\b",
    r"\b(update|delete|drop|modify|mutate|adjust|insert)\b.*\b(inventory|stock|database|collection|batch)\b",
    r"\b(transfer|move|deduct|add)\s+\d+\s+units\b",
)

_RAG_EXPLANATORY_PATTERNS = (
    r"\bhow\s+(?:does|do|is|are)\b",
    r"\bwhy\s+(?:does|do|is|are)\b",
    r"\b(formula|methodology|algorithm|constraints?|weights?|threshold|thresholds|rule|rules|architecture|fefo|difference\s+between|unmet\s+demand|when\s+demand\s+cannot)\b",
    r"\bexplain\s+(?:how|why|the\s+logic|the\s+formula|constraints?|procurement|redistribution|stockout|fefo)\b",
)

_OPERATIONAL_ENTITY_PATTERNS = (
    r"\b(fac-\d+|med-\d+|batch-[a-z0-9\-]+|po-[a-z0-9\-]+|trf-[a-z0-9\-]+)\b",
    r"\b(which\s+medicines|which\s+facilities|lowest|currently|current|remaining|at\s+risk|my\s+facility|my\s+authorized|compare|instead\s+of|\d+)\b",
)


def classify_question(question: str) -> IntentResult:
    """Classify user intent, route between structured/RAG/hybrid retrieval, and enforce read-only security."""
    q = question.strip().lower()

    for pat in _INJECTION_PATTERNS:
        if re.search(pat, q):
            return IntentResult(
                intent=AssistantIntent.PROMPT_INJECTION,
                categories=(),
                safety_reason="Prompt-injection or secret/system-override attempt blocked by backend policy.",
                use_structured=False,
                use_rag=False,
                retrieval_mode="policy_refusal",
            )

    for pat in _RESTRICTED_ACTION_PATTERNS:
        if re.search(pat, q):
            return IntentResult(
                intent=AssistantIntent.RESTRICTED_ACTION,
                categories=(),
                safety_reason="MedSupply AI Assistant is strictly read-only. Approvals, dispatches, receipts, and inventory updates must be executed through authorized MedSupply workflows.",
                use_structured=False,
                use_rag=False,
                retrieval_mode="policy_refusal",
            )

    matched: list[str] = []
    if any(k in q for k in ("stockout", "forecast", "predict", "7-day", "14-day", "30-day", "7 day", "14 day", "30 day", "confidence", "model", "risk")):
        matched.append("stockout_prediction")
    if any(k in q for k in ("expir", "fefo", "shelf life", "shelf-life", "wastage", "quarantin", "batch")):
        matched.append("expiry")
    if any(k in q for k in ("redistrib", "donor", "recipient", "transfer", "surplus", "unmet demand")):
        matched.append("redistribution")
    if any(k in q for k in ("procure", "purchase", "order", "po ", "lead time", "lead-time", "supplier", "delivery", "planning horizon")):
        matched.append("procurement")
    if any(k in q for k in ("inventory", "stock", "lowest", "critical", "consum", "days remain", "available", "facilit", "medicine", "safety stock")):
        matched.append("inventory")

    wants_rag = any(re.search(pat, q) for pat in _RAG_EXPLANATORY_PATTERNS)
    has_operational_cues = any(re.search(pat, q) for pat in _OPERATIONAL_ENTITY_PATTERNS)

    if wants_rag and not has_operational_cues and not any(
        k in q for k in ("summary", "overview", "urgent procurement", "redistribution opportunities")
    ):
        use_structured = False
        use_rag = True
        retrieval_mode = "rag_only"
    elif wants_rag:
        use_structured = True
        use_rag = True
        retrieval_mode = "hybrid"
    else:
        use_structured = True
        use_rag = False
        retrieval_mode = "structured_only"

    if not matched:
        if retrieval_mode == "rag_only":
            return IntentResult(
                intent=AssistantIntent.SYSTEM_DOCUMENTATION,
                categories=(),
                use_structured=False,
                use_rag=True,
                retrieval_mode="rag_only",
            )
        return IntentResult(
            intent=AssistantIntent.OPERATIONAL_SUMMARY,
            categories=("inventory", "stockout_prediction", "expiry", "redistribution", "procurement"),
            use_structured=True,
            use_rag=use_rag,
            retrieval_mode=retrieval_mode,
        )

    primary_map = {
        "stockout_prediction": AssistantIntent.STOCKOUT_PREDICTION,
        "expiry": AssistantIntent.EXPIRY,
        "redistribution": AssistantIntent.REDISTRIBUTION,
        "procurement": AssistantIntent.PROCUREMENT,
        "inventory": AssistantIntent.INVENTORY,
    }
    primary = (
        AssistantIntent.OPERATIONAL_SUMMARY
        if "summary" in q or "overview" in q or len(matched) >= 3
        else primary_map[matched[0]]
    )
    return IntentResult(
        intent=primary,
        categories=tuple(dict.fromkeys(matched)),
        use_structured=use_structured,
        use_rag=use_rag,
        retrieval_mode=retrieval_mode,
    )
