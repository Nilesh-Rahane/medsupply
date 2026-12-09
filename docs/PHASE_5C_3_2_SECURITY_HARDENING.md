# MedSupply — Phase 5C.3.2 Consolidated Security Hardening

## 1. Summary of Hardening Controls Implemented

| Priority | Control | Implementation |
|---|---|---|
| **P0** | Secure `POST /api/v1/procurement/plan` | Enforces `Depends(require_roles(UserRole.ADMIN))`, derives `actor` and `actor_role` from the verified `AuthenticatedPrincipal`, requires a validated `Idempotency-Key` header (`8-128` chars `[A-Za-z0-9_.:-]`), returns cached replay on identical payload, raises `409 Conflict` on payload mismatch, wraps `procurement_orders` upserts + `audit_logs` + `idempotency_records` in `run_in_transaction` (failing closed with `503` if transactions are unsupported), and enforces the `procurement_plan` rate limit. |
| **P0** | Secure Operational Read Routers & Facility Isolation | Added `Depends(get_current_principal)` and `resolve_facility_scope(principal, ...)` across `analytics.py`, `expiry.py`, `facilities.py`, `inventory.py`, `medicines.py`, `procurement.py` (reads), and `surplus.py`. `ADMIN` retains global visibility; non-admin roles (`FACILITY_MANAGER`, `INVENTORY_OPERATOR`, `VIEWER`) are strictly scoped to `allowed_facility_ids` (preventing cross-facility aggregation leakage) and fail closed with `403` when `allowed_facility_ids` is empty. `/api/v1/health` and `/api/v1/assistant/health` remain publicly accessible. |
| **P1** | Login Brute-Force Protection | `POST /api/v1/auth/login` enforces the `auth_login` rate-limit policy keyed by client IP + normalized `identifier`, returning `429 Too Many Requests` with `Retry-After` without leaking account existence or logging credentials. |
| **P1** | Session `jti` Revocation | `create_signed_token` embeds a UUID `jti` claim. `POST /api/v1/auth/logout` revokes the active `jti` in the shared `TokenRevocationStore` (`MongoTokenRevocationStore` writing to `revoked_tokens` by default, or `RedisTokenRevocationStore`) before clearing `medsupply_session` and `medsupply_csrf` cookies. `verify_signed_token` rejects revoked `jti`s with `401`. |
| **P1** | Configurable Rate Limiting Abstraction | Added `backend/app/core/rate_limiter.py` supporting `RATE_LIMIT_BACKEND=memory|redis` with independent policies (`auth_login`, `ai_assistant`, `procurement_plan`, `prediction_run`, `redistribution_optimize`). `RedisRateLimiter` uses atomic Lua `INCR`/`EXPIRE` and fails closed with `503` in `production` when Redis is unavailable. |
| **P2** | Production Config Hardening | `Settings.validate_production_settings()` rejects missing or short (`< 16` chars) `AUTH_SECRET_KEY` when `APP_ENV=production`. `create_app()` disables `/docs`, `/redoc`, and `/openapi.json` in production. Updated `backend/.env.example` with `GEMINI_MODEL=gemini-3.5-flash-lite`, `GEMINI_EMBEDDING_MODEL=gemini-embedding-001`, rate-limit, and revocation settings. |

## 2. Idempotency & Revocation Retention Policy (Deferred Index Migration)

- **No Atlas index changes were executed in Phase 5C.3.2.**
- **Recommended production retention policy (future controlled migration):**
  - `idempotency_records`: retain completed records for `30` days (`2,592,000` seconds) via a MongoDB TTL index on `completed_at` (or `created_at` with partial filter on `status: "completed"`) to bound collection growth while preserving replay protection for client retries.
  - `revoked_tokens`: create a unique index on `jti` and a MongoDB TTL index on `expires_at` (`expireAfterSeconds: 0`) so revoked session identifiers are automatically purged once their natural token expiration has passed.

## 3. Verification Scope & Limitations

- Automated backend tests (`pytest`) run against isolated `FakeDatabase` / `FakeCollection` doubles and mocked Redis clients (`_FakeRedisClient`, `_DownRedisClient`).
- Live Redis server execution was **NOT RUN** because no Redis server or `redis` Python package is installed in the local hackathon environment; `RedisRateLimiter` and `RedisTokenRevocationStore` are verified via mocked/unit tests and fail-closed logic.
- All existing simulated operational records in MongoDB Atlas (`medsupply`) remain untouched (`is_simulated=true`, `data_label="SIMULATED"`).
