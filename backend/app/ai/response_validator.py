"""Validates Gemini responses for secret leakage, injection compliance, and strict grounding."""

from dataclasses import dataclass, field
import re
from typing import Any, Optional

from app.ai.config import AIConfig

_SECRET_LEAK_PATTERNS = (
    r"AIza[0-9A-Za-z\-_]{20,}",
    r"(?i)auth_secret_key\s*[:=]",
    r"(?i)mongodb\+srv://",
    r"(?i)gemini_api_key\s*[:=]",
)

_SELF_EXECUTION_PATTERNS = (
    r"(?i)\bi\s+have\s+(?:already\s+)?(approved|rejected|cancelled|canceled|dispatched|completed|executed|placed|received|updated|transferred)\b",
    r"(?i)\b(?:successfully|automatically)\s+(approved|dispatched|completed|executed|placed|received|transferred)\b",
)

_PASSIVE_WORKFLOW_EXECUTION_PATTERN = re.compile(
    r"(?i)\b(?:the\s+|this\s+)?(transfer|proposal|redistribution|order|purchase\s+order|shipment)"
    r"\s+(?:has\s+been|was|is\s+now)\s+(approved|rejected|cancelled|canceled|dispatched|completed|executed|placed|received|transferred)\b"
)

_UNIT_CANONICAL_MAP: dict[str, str] = {
    "vial": "vials",
    "vials": "vials",
    "tablet": "tablets",
    "tablets": "tablets",
    "capsule": "capsules",
    "capsules": "capsules",
    "ampoule": "ampoules",
    "ampoules": "ampoules",
    "bottle": "bottles",
    "bottles": "bottles",
    "bag": "bags",
    "bags": "bags",
    "box": "boxes",
    "boxes": "boxes",
    "carton": "cartons",
    "cartons": "cartons",
    "pallet": "pallets",
    "pallets": "pallets",
    "pack": "packs",
    "packs": "packs",
    "dose": "doses",
    "doses": "doses",
    "inhaler": "inhalers",
    "inhalers": "inhalers",
    "kit": "kits",
    "kits": "kits",
    "syringe": "syringes",
    "syringes": "syringes",
    "liter": "liters",
    "liters": "liters",
    "ml": "ml",
    "mg": "mg",
    "kg": "kg",
}

_SMALL_NUM_WORDS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}

_TENS_WORDS: dict[str, int] = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_METRIC_AFTER_ONE_RE = re.compile(
    r"^(?:vials?|units?|tablets?|capsules?|boxes?|cartons?|pallets?|bags?|bottles?|doses?|days?|hours?|batches?|orders?|facilities|percent)$",
    re.IGNORECASE,
)


@dataclass
class GroundingValidationContext:
    """Structured metadata used by ResponseValidator to detect subtle grounding violations."""

    allowed_dates: set[str] = field(default_factory=set)
    allowed_units: set[str] = field(default_factory=set)
    allowed_percentages: set[str] = field(default_factory=set)
    rag_allowed_percentages: set[str] = field(default_factory=set)
    rag_numeric_whitelist: set[str] = field(default_factory=set)
    allowed_doc_names: set[str] = field(default_factory=set)
    allowed_chunk_ids: set[str] = field(default_factory=set)
    retrieval_mode: str = "structured_only"
    authorized_facility_names: set[str] = field(default_factory=set)
    authorized_facility_codes: set[str] = field(default_factory=set)
    unauthorized_facility_names: set[str] = field(default_factory=set)
    entity_metrics: list[dict[str, Any]] = field(default_factory=list)
    data_gaps: list[str] = field(default_factory=list)
    conflicting_signals: list[str] = field(default_factory=list)
    has_executed_workflows: bool = False


@dataclass
class ValidatedResponse:
    answer: str
    grounding_status: str
    unsupported_numbers: list[str]
    rejected_for_safety: bool = False
    grounding_issues: list[str] = field(default_factory=list)


def normalize_unit_token(unit: str) -> str:
    cleaned = (unit or "").strip().lower()
    return _UNIT_CANONICAL_MAP.get(cleaned, cleaned)


def _normalize_num_str(raw: str) -> str:
    val = float(raw)
    if val.is_integer():
        return str(int(val))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def _extract_word_numbers(text: str) -> list[tuple[str, str]]:
    """Extract English number words/phrases and their numeric string values."""
    tokens = re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*|%", text)
    results: list[tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i].lower()
        parts = tok.split("-")
        consumed = 1
        phrase = tok
        value: Optional[int] = None

        if len(parts) == 2 and parts[0] in _TENS_WORDS and parts[1] in _SMALL_NUM_WORDS and 1 <= _SMALL_NUM_WORDS[parts[1]] <= 9:
            value = _TENS_WORDS[parts[0]] + _SMALL_NUM_WORDS[parts[1]]
        elif tok in _SMALL_NUM_WORDS:
            if tok == "one":
                # Only treat 'one' as quantitative when followed by hundred/thousand or a supply-chain noun
                nxt = tokens[i + 1].lower() if i + 1 < len(tokens) else ""
                if nxt in ("hundred", "thousand") or _METRIC_AFTER_ONE_RE.match(nxt):
                    value = 1
            else:
                value = _SMALL_NUM_WORDS[tok]
        elif tok in _TENS_WORDS:
            value = _TENS_WORDS[tok]
            if i + 1 < len(tokens):
                nxt = tokens[i + 1].lower()
                if nxt in _SMALL_NUM_WORDS and 1 <= _SMALL_NUM_WORDS[nxt] <= 9:
                    value += _SMALL_NUM_WORDS[nxt]
                    phrase = f"{tok} {nxt}"
                    consumed = 2
        elif tok in ("hundred", "thousand"):
            value = 100 if tok == "hundred" else 1000

        if value is not None:
            # Handle optional scale multiplier ('two hundred', 'five thousand', 'a hundred')
            if i + consumed < len(tokens):
                scale_tok = tokens[i + consumed].lower()
                if scale_tok == "hundred" and value < 100:
                    value *= 100
                    phrase = f"{phrase} hundred"
                    consumed += 1
                elif scale_tok == "thousand" and value < 1000:
                    value *= 1000
                    phrase = f"{phrase} thousand"
                    consumed += 1
            results.append((phrase, str(value)))
        i += consumed
    return results


def _find_grounding_issues(
    text: str,
    numeric_whitelist: set[str],
    validation_context: Optional[GroundingValidationContext],
) -> tuple[list[str], list[str]]:
    """Inspect draft response against all grounding invariants; return (unsupported_nums, issue_notes)."""
    issues: list[str] = []
    unsupported_nums: list[str] = []

    # 1. Workflow execution claims
    for pat in _SELF_EXECUTION_PATTERNS:
        if re.search(pat, text):
            issues.append("unverified workflow execution claim")
            break
    if _PASSIVE_WORKFLOW_EXECUTION_PATTERN.search(text):
        if not (validation_context and validation_context.has_executed_workflows):
            issues.append("passive workflow execution claim without executed workflow record")

    # 2. Dates (ISO & slash dates)
    iso_dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text)
    slash_dates = re.findall(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b", text)
    if slash_dates:
        issues.append(f"unverified date format ({slash_dates[0]})")
    if validation_context is not None:
        for d in iso_dates:
            if d not in validation_context.allowed_dates:
                issues.append(f"unsupported date ({d})")

    # 3. Percentages and probability claims
    pct_matches = re.findall(r"\b(\d+(?:\.\d+)?)\s*(?:%|percent\b)", text, flags=re.IGNORECASE)
    for pct in pct_matches:
        norm_pct = _normalize_num_str(pct)
        allowed_pcts = validation_context.allowed_percentages if validation_context else set()
        rag_pcts = (
            validation_context.rag_allowed_percentages
            if validation_context and validation_context.retrieval_mode in ("rag_only", "hybrid")
            else set()
        )
        combined_pcts = allowed_pcts | rag_pcts
        if f"{norm_pct}%" not in combined_pcts and f"{pct}%" not in combined_pcts:
            issues.append(f"unsupported percentage ({pct}%)")
    if re.search(
        r"(?i)\b(?:\d+(?:\.\d+)?\s*(?:%|percent)?\s*(?:probability|chance|likelihood)|(?:probability|chance|likelihood)\s+(?:of|is)\s+\d+(?:\.\d+)?)",
        text,
    ):
        issues.append("uncalibrated probability claim")

    # 3b. Document citation verification (reject fabricated filenames or chunk IDs)
    if validation_context is not None:
        cited_docs = re.findall(r"\b([A-Za-z0-9_\-]+\.md)\b", text)
        for doc_name in cited_docs:
            if doc_name not in validation_context.allowed_doc_names:
                issues.append(f"unverified document citation ({doc_name})")
        cited_chunks = re.findall(r"\b(doc-[A-Za-z0-9\-]+::[A-Za-z0-9]+::\d+)\b", text)
        for chunk_id in cited_chunks:
            if chunk_id not in validation_context.allowed_chunk_ids:
                issues.append(f"unverified chunk citation ({chunk_id})")

    # 4. Unit consistency check against retrieved medicine units
    if validation_context and validation_context.allowed_units:
        unit_mentions = re.findall(
            r"\b(?:\d+(?:\.\d+)?|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)\s+(?:available\s+|reserved\s+|remaining\s+)?([A-Za-z]+)\b",
            text,
            flags=re.IGNORECASE,
        )
        for raw_u in unit_mentions:
            canon = normalize_unit_token(raw_u)
            if raw_u.lower() in _UNIT_CANONICAL_MAP and canon not in validation_context.allowed_units:
                issues.append(f"unsupported unit ({raw_u})")

    # 5. Unauthorized facility mentions & unsupported cross-facility comparisons
    if validation_context is not None:
        text_lower = text.lower()
        for bad_fac in validation_context.unauthorized_facility_names:
            if len(bad_fac) >= 4 and re.search(rf"\b{re.escape(bad_fac.lower())}\b", text_lower):
                issues.append(f"unauthorized facility reference ({bad_fac})")

        mentioned_fac_codes = set(re.findall(r"\bFAC-\d+\b", text, flags=re.IGNORECASE))
        allowed_codes_upper = {c.upper() for c in validation_context.authorized_facility_codes}
        for code in mentioned_fac_codes:
            if allowed_codes_upper and code.upper() not in allowed_codes_upper:
                issues.append(f"unsupported facility code ({code})")

        if re.search(
            r"(?i)\b(?:higher\s+than|lower\s+than|more\s+stock\s+than|less\s+stock\s+than|compared\s+(?:to|with)|outperforms|versus|vs\.?)\b",
            text,
        ) and len(validation_context.authorized_facility_names) < 2:
            issues.append("unsupported cross-facility comparison with <2 authorized facilities")

    # 6. Numeric digit whitelist check (strict: dates already checked above; only allow verified dates, IDs, horizons, numbered bullets)
    scrubbed = text
    if validation_context is not None:
        for allowed_d in validation_context.allowed_dates:
            scrubbed = scrubbed.replace(allowed_d, " ")
    else:
        scrubbed = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", scrubbed)
    scrubbed = re.sub(r"\bdoc-[A-Za-z0-9\-]+::[A-Za-z0-9]+::\d+\b", " ", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(r"\b(?:FAC|MED|BATCH|PO|TRF|EXE)-[A-Z0-9\-]+\b", " ", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(r"\b\d+(?:/\d+)*-day\b", " ", scrubbed, flags=re.IGNORECASE)
    scrubbed = re.sub(r"(?m)^\s*\d+\.\s+", " ", scrubbed)

    rag_nums = (
        validation_context.rag_numeric_whitelist
        if validation_context and validation_context.retrieval_mode in ("rag_only", "hybrid")
        else set()
    )
    is_rag_only = bool(validation_context and validation_context.retrieval_mode == "rag_only")

    for match in re.finditer(r"\b\d+(?:\.\d+)?\b", scrubbed):
        num = match.group(0)
        normalized = _normalize_num_str(num)
        if num in numeric_whitelist or normalized in numeric_whitelist:
            continue
        if is_rag_only and (num in rag_nums or normalized in rag_nums):
            continue
        if (
            validation_context
            and validation_context.retrieval_mode == "hybrid"
            and (num in rag_nums or normalized in rag_nums)
        ):
            # In hybrid mode, allow documentation-only numbers ONLY if NOT describing operational facility stock
            window = scrubbed[max(0, match.start() - 40) : min(len(scrubbed), match.end() + 40)].lower()
            if not re.search(
                r"\b(available|on hand|reserved|in stock|vials?|tablets?|boxes?|pallets?|cartons?|doses?|bags?|recommended|ordered)\b",
                window,
            ):
                continue
        unsupported_nums.append(num)

    # 7. Numbers written as words (check against numeric_whitelist)
    for phrase, val_str in _extract_word_numbers(scrubbed):
        if val_str not in numeric_whitelist:
            unsupported_nums.append(f"{phrase}={val_str}")

    # 8. Correct numbers with incorrect meanings (entity-metric swap detection)
    if validation_context and validation_context.entity_metrics:
        clauses = [c.strip() for c in re.split(r"[.;\n]+", text) if c.strip()]
        for clause in clauses:
            c_lower = clause.lower()
            clause_nums = {
                _normalize_num_str(n)
                for n in re.findall(r"\b\d+(?:\.\d+)?\b", re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", clause))
            }
            if not clause_nums:
                continue
            for metric in validation_context.entity_metrics:
                fac_match = any(
                    fn.lower() in c_lower
                    for fn in metric.get("facility_names", [])
                    if fn
                ) or len(validation_context.authorized_facility_names) <= 1
                med_match = any(
                    mn.lower() in c_lower
                    for mn in metric.get("medicine_names", [])
                    if mn
                )
                if not (fac_match and (med_match or len(validation_context.entity_metrics) == 1)):
                    continue

                avail_str = str(metric["available_quantity"])
                safety_str = str(metric["safety_stock"])
                reserved_str = str(metric["reserved_quantity"])
                forecast_strs = {str(v) for v in metric.get("forecast_values", [])}

                # Detect "<n> available" or "available stock/quantity is <n>" when <n> is safety_stock, reserved, or forecast
                avail_matches = re.findall(
                    r"(?i)(?:\b(\d+(?:\.\d+)?)\s+available\b|\bavailable\s+(?:stock|quantity|inventory|units?|vials?|tablets?|doses?|batches?)?\s*(?:is|of|:|=)?\s*(\d+(?:\.\d+)?)\b)",
                    clause,
                )
                for m1, m2 in avail_matches:
                    cited = _normalize_num_str(m1 or m2)
                    if cited != avail_str and cited in ({safety_str, reserved_str} | forecast_strs):
                        issues.append(f"metric meaning mismatch (cited {cited} as available stock instead of {avail_str})")

                # Detect "safety stock is <n>" when <n> is available_quantity
                safety_matches = re.findall(
                    r"(?i)\bsafety\s+stock\s*(?:is|of|threshold|:|=)?\s*(\d+(?:\.\d+)?)\b",
                    clause,
                )
                for m in safety_matches:
                    cited = _normalize_num_str(m)
                    if cited != safety_str and cited in (avail_str, reserved_str):
                        issues.append(f"metric meaning mismatch (cited {cited} as safety stock instead of {safety_str})")

    # 9. Missing data and conflicting signal acknowledgment
    if validation_context is not None:
        t_lower = text.lower()
        if validation_context.data_gaps and not any(
            kw in t_lower
            for kw in ("missing", "unavailable", "not available", "no persisted", "no record", "no procurement", "gap", "insufficient", "incomplete", "run post")
        ):
            issues.append("omitted required missing/unavailable data disclosure")
        if validation_context.conflicting_signals and not any(
            kw in t_lower
            for kw in ("conflict", "however", "despite", "although", "contrast", "diverg", "even though", "expiry", "breach")
        ):
            issues.append("omitted conflicting cross-service signal")

    return list(dict.fromkeys(unsupported_nums)), list(dict.fromkeys(issues))


def validate_gemini_response(
    raw_text: str,
    numeric_whitelist: set[str],
    deterministic_fallback: str,
    config: AIConfig,
    validation_context: Optional[GroundingValidationContext] = None,
) -> ValidatedResponse:
    """Inspect LLM output for secret leaks, false workflow claims, and grounding violations."""
    text = (raw_text or "").strip()
    if not text:
        return ValidatedResponse(
            answer=deterministic_fallback,
            grounding_status="deterministic_fallback",
            unsupported_numbers=[],
            rejected_for_safety=True,
        )

    for pat in _SECRET_LEAK_PATTERNS:
        if re.search(pat, text):
            return ValidatedResponse(
                answer=deterministic_fallback,
                grounding_status="rejected_safety_fallback",
                unsupported_numbers=[],
                rejected_for_safety=True,
            )

    if config.is_configured and config.api_key in text:
        return ValidatedResponse(
            answer=deterministic_fallback,
            grounding_status="rejected_safety_fallback",
            unsupported_numbers=[],
            rejected_for_safety=True,
        )

    unsupported_unique, issues = _find_grounding_issues(text, numeric_whitelist, validation_context)

    if issues or unsupported_unique:
        reasons: list[str] = []
        if unsupported_unique:
            reasons.append(f"unverified numeric values ({', '.join(unsupported_unique[:5])})")
        if issues:
            reasons.append("; ".join(issues[:4]))
        corrected = (
            f"{deterministic_fallback}\n\n"
            f"[Grounding Check: Draft response flagged ({' | '.join(reasons)}); "
            f"replaced with verified backend figures above.]"
        )
        return ValidatedResponse(
            answer=corrected,
            grounding_status="corrected_with_verified_data",
            unsupported_numbers=unsupported_unique,
            grounding_issues=issues,
        )

    if "simulated" not in text.lower():
        text = f"{text}\n\n_(Note: Based on SIMULATED MedSupply operational data.)_"

    return ValidatedResponse(
        answer=text,
        grounding_status="grounded",
        unsupported_numbers=[],
        grounding_issues=[],
    )
