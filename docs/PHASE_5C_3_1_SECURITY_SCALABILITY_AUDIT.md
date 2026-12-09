# MedSupply — Phase 5C.3.1 Security & Scalability Audit
**Production Security, RBAC, Distributed Rate Limiting, Session Revocation & Multi-Worker Audit**

> **Audit-only phase.** Zero application source files, `.env` configurations, dependencies, or live MongoDB Atlas records/indexes were modified.

---

## 1. Existing Architecture Summary
MedSupply is a FastAPI + PyMongo + Pydantic v2 modular monolith backed by MongoDB Atlas (`medsupply`, 3-node replica set `atlas-10x7fd-shard-0`), paired with a React 18 + Vite + Axios frontend. Authentication uses PBKDF2/salted password hashing, HMAC-SHA256 signed session tokens in `HttpOnly` cookies (`medsupply_session`), double-submit CSRF tokens (`medsupply_csrf` + `X-CSRF-Token`), and 4 RBAC roles (`ADMIN`, `FACILITY_MANAGER`, `INVENTORY_OPERATOR`, `VIEWER`).

---

## 2. Security Findings & Risk Classification

| ID | Area | Status | Risk | Evidence |
|---|---|---|---|---|
| SEC-01 | Missing Auth/RBAC on `POST /procurement/plan` | **FAIL** | **CRITICAL** | [procurement.py](file:///d:/MedSupply/backend/app/api/v1/procurement.py#L26) has no `require_roles(UserRole.ADMIN)` or `Idempotency-Key`. |
| SEC-02 | Missing Auth/Facility Scope on Read Routers | **FAIL** | **HIGH** | [analytics.py](file:///d:/MedSupply/backend/app/api/v1/analytics.py#L21-L84), [expiry.py](file:///d:/MedSupply/backend/app/api/v1/expiry.py#L19-L59), [facilities.py](file:///d:/MedSupply/backend/app/api/v1/facilities.py#L13), [inventory.py](file:///d:/MedSupply/backend/app/api/v1/inventory.py#L13-L31), [medicines.py](file:///d:/MedSupply/backend/app/api/v1/medicines.py#L13), [procurement.py](file:///d:/MedSupply/backend/app/api/v1/procurement.py#L35-L66), [surplus.py](file:///d:/MedSupply/backend/app/api/v1/surplus.py#L14-L27) lack `Depends(get_current_principal)`. |
| SEC-03 | Stateless Session Token Revocation | **WARNING** | **HIGH** | [auth.py](file:///d:/MedSupply/backend/app/core/auth.py#L94-L170) lacks `jti` / revocation list; `/auth/logout` ([auth.py](file:///d:/MedSupply/backend/app/api/v1/auth.py#L53-L62)) clears cookies only, leaving copied tokens valid until `exp`. |
| SEC-04 | Login Brute-Force Protection Missing | **FAIL** | **HIGH** | `POST /api/v1/auth/login` ([auth.py](file:///d:/MedSupply/backend/app/api/v1/auth.py#L14-L42)) has no per-IP / per-username rate limit or lockout. |
| SEC-05 | In-Memory Rate Limiter Not Distributed | **WARNING** | **MEDIUM** | `SlidingWindowRateLimiter` ([assistant_service.py](file:///d:/MedSupply/backend/app/services/assistant_service.py#L36-L61)) is process-local (`dict` + `threading.Lock`), resets on restart, and only protects `/assistant/*`. |
| SEC-06 | OpenAPI/Swagger Docs Always Enabled | **WARNING** | **LOW** | `create_app()` ([main.py](file:///d:/MedSupply/backend/app/main.py#L35-L40)) exposes `/docs`, `/redoc`, `/openapi.json` even when `app_env == "production"`. |
| SEC-07 | Startup Secret Validation & `.env.example` Drift | **WARNING** | **MEDIUM** | [config.py](file:///d:/MedSupply/backend/app/core/config.py#L49) allows `auth_secret_key=""` at startup; [`.env.example`](file:///d:/MedSupply/backend/.env.example#L11) lists `gemini-4-hydrogen` instead of `gemini-3.5-flash-lite`. |
| SEC-08 | HMAC, HttpOnly Cookie, CSRF, CORS, `.gitignore` | **PASS** | — | Timing-safe `hmac.compare_digest` ([auth.py](file:///d:/MedSupply/backend/app/core/auth.py#L142)), `HttpOnly` + `SameSite=lax` + `Secure` in prod ([auth.py](file:///d:/MedSupply/backend/app/api/v1/auth.py#L24-L41)), wildcard CORS origins stripped ([config.py](file:///d:/MedSupply/backend/app/core/config.py#L70-L76)), `.env` ignored ([`.gitignore`](file:///d:/MedSupply/.gitignore#L2-L6)), no `localStorage`/`sessionStorage` token storage. |

---

## 3. Scalability Findings
1. **Multi-Worker Rate Limiting (`WARNING`):** `SlidingWindowRateLimiter` only enforces limits within a single Python process. Under `N` Gunicorn/Uvicorn workers, effective limits multiply by `N`.
2. **Multi-Worker Idempotency Locks (`PASS` with DB backing, `WARNING` on process locks):** `_PRED_IDEMPOTENCY_LOCK` ([stockout_service.py](file:///d:/MedSupply/backend/app/services/stockout_service.py#L49)) and `_OPT_IDEMPOTENCY_LOCK` ([redistribution_service.py](file:///d:/MedSupply/backend/app/services/redistribution_service.py#L40)) serialize within one process; cross-worker uniqueness is enforced by Atlas unique indexes (`uq_prediction_run_facility_medicine_horizon`, `proposal_code_1`, `operation_1_idempotency_key_1`) and multi-document transactions.
3. **Unbounded `idempotency_records` Growth (`WARNING`):** `idempotency_records` has no TTL index (`expireAfterSeconds=None`), so completed records accumulate indefinitely.
4. **Redis Dependency (`NOT VERIFIED` / Absent):** `redis` is not in [requirements.txt](file:///d:/MedSupply/backend/requirements.txt).

---

## 4. Existing Controls That Must Remain Unchanged
- `create_signed_token` / `verify_signed_token` HMAC-SHA256 verification and `HttpOnly` + `SameSite` + `Secure` cookie attributes.
- Double-submit CSRF (`medsupply_csrf` cookie + `X-CSRF-Token` header) and `apiClient` Axios interceptor.
- Fail-closed `run_in_transaction` (`TransactionUnsupportedError` -> HTTP `503`).
- `ResponseValidator` numeric grounding, prompt-injection guards, and `SIMULATED` data labels.
- Existing `prediction_results`, `transfer_proposals`, and `idempotency_records` unique indexes.

---

## 5. Recommended Architecture & Proposals (Design Only)

### A. Redis-Backed Shared Rate Limiter Proposal
- **Dependency:** Optional `redis>=5.0.0` (keep local development functional without Redis via explicit `RATE_LIMIT_BACKEND=memory|redis` setting).
- **Production Fail-Closed Policy:** When `app_env == "production"` and `RATE_LIMIT_BACKEND=redis`, Redis unavailability must **NOT** silently pass rate checks on `/auth/login` or `/assistant/chat`; return `503 Service Unavailable` (`RATE_LIMITER_UNAVAILABLE`) or fall back only when explicitly configured (`RATE_LIMIT_FAIL_OPEN=false` default in prod).
- **Per-Endpoint Tiers:**
  - `auth_login`: e.g. `5 req / 60s` per `(ip, username_hash)` (never store raw passwords or tokens in Redis!).
  - `ai_assistant`: `30 req / 60s` per `actor_id`.
  - `ml_optimize_gen`: `5 req / 300s` per `actor_id` (`/predictions/run`, `/redistribution/optimize`, `/procurement/plan`).

### B. Session Revocation Proposal
- Add a UUID `jti` claim to `create_signed_token` ([auth.py](file:///d:/MedSupply/backend/app/core/auth.py#L108)).
- Store revoked `jti` hashes (with `expires_at` matching token `exp`) in Redis (`SETEX`) or MongoDB `revoked_tokens` collection (with a TTL index on `expires_at`).
- On `/auth/logout`, record the `jti` in the revocation store before clearing cookies; in `verify_signed_token` / `get_current_principal`, reject any revoked `jti` with `401 AuthenticationError`.

### C. Idempotency Retention Recommendation
- **Prediction & Optimization Runs (`prediction_run`, `redistribution_optimize`):** Retain `7–30 days` via TTL index on `completed_at` (with `expireAfterSeconds`), while keeping `audit_logs` permanent for compliance traceability.
- **Transfer Dispatch / Completion (`transfer_dispatch`, `transfer_complete`):** Retain **permanently** (no TTL) or `>= 1 year` because these represent physical inventory mutations where late retries must never re-execute.
- **In-Progress Recovery:** Current design writes `idempotency_records` only on commit inside `run_in_transaction`, preventing stuck `in_progress` records.

### D. Multi-Worker Concurrency Strategy
- Keep MongoDB unique indexes + `run_in_transaction` as the cross-worker source of truth; treat `_PRED_IDEMPOTENCY_LOCK` / `_OPT_IDEMPOTENCY_LOCK` as single-process optimizations only, and map `DuplicateKeyError` / `WriteConflict` inside concurrent workers to clean `409` or cached `200` idempotency lookup.

### E. RBAC Remediation Plan
1. Secure `POST /api/v1/procurement/plan` with `Depends(require_roles(UserRole.ADMIN))` + `Idempotency-Key`.
2. Add `Depends(get_current_principal)` + `allowed_facility_ids` filtering to `analytics`, `expiry`, `facilities`, `inventory`, `medicines`, `procurement` (reads), and `surplus` routers (updating frontend/test callers cleanly).

---

## 6. Missing Security Tests (Test Plan for Phase 5C.3.2)
- `POST /api/v1/auth/login` brute-force rate-limit & lockout tests.
- Token revocation (`jti` blacklist) after `/auth/logout` replay rejection (`401`).
- Redis-backed rate limiter unit tests (shared bucket, Redis unavailable fail-closed `503` in prod, dev memory fallback).
- RBAC & facility-isolation tests on `analytics`, `expiry`, `inventory`, `procurement`, and `surplus` endpoints.
- Production startup fail-fast test when `AUTH_SECRET_KEY` is missing in `app_env="production"`.

---

## 7. Prioritized Implementation Roadmap (Phase 5C.3.2+)
1. **P0 (Critical):** Secure `POST /procurement/plan` + read-only operational routers (`analytics`, `expiry`, `inventory`, `facilities`, `medicines`, `procurement`, `surplus`) with `get_current_principal` / `require_roles` and facility scoping.
2. **P1 (High):** Implement `jti` session revocation on `/auth/logout` and login brute-force rate limiting.
3. **P1 (High):** Implement configurable Redis-backed rate limiter (`memory` dev fallback, fail-closed prod mode).
4. **P2 (Medium):** Fail-fast `AUTH_SECRET_KEY` check on production startup, disable `/docs` in production, align `.env.example`, and add `idempotency_records` retention policy for `prediction_run` / `redistribution_optimize`.

---

## 8. Rollback & Compatibility Considerations
- Adding `jti` to `create_signed_token` must treat legacy tokens without `jti` gracefully during rollout (or invalidate them on secret rotation).
- Adding `get_current_principal` to read routers requires all frontend API calls to use `apiClient` (`withCredentials: true`, already verified in place) and existing pytest fixtures to include auth headers.
