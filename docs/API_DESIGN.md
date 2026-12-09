# MedSupply API Design (`/api/v1`)

All endpoints return JSON. Errors follow a standardized envelope:

```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "Human-readable message",
    "details": null
  }
}
```

## Phase 1 Endpoints

### Health & Admin
- `GET /api/v1/health` — Returns `"ok"` or `"degraded"` with `database_connected` and `gemini_configured`.
- `POST /api/v1/admin/seed` — Idempotently seeds simulated facilities, medicines, 120-day consumption history, expiry batches, inventory, and procurement orders.

### Facilities, Medicines & Inventory
- `GET /api/v1/facilities` — Paginated list (`region`, `facility_type`, `page`, `page_size`).
- `GET /api/v1/medicines` — Paginated list (`category`, `is_critical`, `page`, `page_size`).
- `GET /api/v1/inventory` — Paginated enriched inventory (`facility_id`, `medicine_id`, `page`, `page_size`).
- `GET /api/v1/inventory/{facility_id}` — Facility inventory breakdown (`404` if missing).

## Phase 2 Endpoints (Inventory, Expiry & Surplus Intelligence)

### Inventory & Consumption Analytics (`/analytics`)
- `GET /api/v1/analytics/overview` — Network stock overview, risk status distribution, critical facilities, facility summaries, and medicine summaries (`start_date`, `end_date`).
- `GET /api/v1/analytics/inventory` — Paginated inventory positions with configurable risk status (`facility_id`, `medicine_id`, `status`, `start_date`, `end_date`, `page`, `page_size`).
- `GET /api/v1/analytics/inventory/{facility_id}` — Facility-wise stock summary and risk items (`start_date`, `end_date`).
- `GET /api/v1/analytics/medicine/{medicine_id}` — Medicine-wise network summary and facility positions (`start_date`, `end_date`).
- `GET /api/v1/analytics/consumption` — Daily consumption trends and top consumed medicines via MongoDB aggregations (`start_date`, `end_date`, `facility_id`, `medicine_id`, `top_limit`).

### Medicine Expiry Intelligence (`/expiry`)
- `GET /api/v1/expiry/overview` — Expiry windows (`expired`, `0-7d`, `0-15d`, `0-30d`, `0-60d`, `0-90d`), status counts, expiring by medicine, expiring by facility, and monthly trends (`facility_id`, `medicine_id`).
- `GET /api/v1/expiry/batches` — Paginated FEFO-sorted batch expiry analysis (`facility_id`, `medicine_id`, `status`, `within_days`, `include_expired`, `start_date`, `end_date`, `page`, `page_size`).
- `GET /api/v1/expiry/critical` — Paginated expired and critically expiring (`<= 7 days`) batches ordered by FEFO (`facility_id`, `medicine_id`, `page`, `page_size`).

### Surplus Detection (`/surplus`)
- `GET /api/v1/surplus/overview` — Network surplus planning indicator summary excluding expired/reserved stock and protecting safety stock (`horizon_days`, `top_limit`).
- `GET /api/v1/surplus/facilities` — Paginated facility × medicine surplus evaluations (`facility_id`, `medicine_id`, `horizon_days`, `only_surplus`, `page`, `page_size`).

## Phase 3 Endpoints (Predictive Stockout Intelligence)

- `POST /api/v1/predictions/run` — Trains/reuses chronological demand models (`moving_average`, `exponential_smoothing`, `random_forest`), selects the best model by validation RMSE, and persists 7-, 14-, and 30-day stockout predictions.
- `GET /api/v1/predictions/overview` — Aggregated stockout risk counts, safety-stock breach count, lead-time risk count, model selection summary, and top critical predictions.
- `GET /api/v1/predictions` — Paginated predictions filterable by `facility_id`, `medicine_id`, `risk_level`, `horizon_days`, `start_date`, `end_date`, `only_latest`.
- `GET /api/v1/predictions/model-performance` — Validation/test MAE, RMSE, WAPE and model selection distribution.
- `GET /api/v1/predictions/facility/{facility_id}` — Predictions for a facility (`404` if missing).
- `GET /api/v1/predictions/medicine/{medicine_id}` — Predictions for a medicine (`404` if missing).
- `GET /api/v1/predictions/forecast/{facility_id}/{medicine_id}` — Multi-horizon (7d, 14d, 30d) forecasts and evaluation metrics for a pair.
- `GET /api/v1/predictions/{prediction_id}` — Single persisted prediction detail (`404` if missing).

## Phase 4A Endpoints (Redistribution Optimization & Procurement Planning)

### Smart Redistribution (`/redistribution`)
- `POST /api/v1/redistribution/optimize` — Runs Google OR-Tools CP-SAT solver to generate surplus-to-shortage recommendations (`status="pending"`, `human_approved=false`, `transfer_executed=false`).
- `GET /api/v1/redistribution/recommendations` — Paginated recommendations filterable by `status`, `facility_id`, `medicine_id`, `run_id`.
- `GET /api/v1/redistribution/recommendations/{recommendation_id}` — Single recommendation detail with full constraints & explainability payload (`404` if missing).
- `GET /api/v1/redistribution/summary` — Summary metrics across pending, approved, rejected, and completed recommendations.

### Intelligent Procurement (`/procurement`)
- `POST /api/v1/procurement/plan` — Generates idempotent procurement recommendations (`target = safety_stock + predicted_daily * (lead_time + planning_horizon)`) excluding reserved & expired stock and filtering incoming POs to the coverage window. Returns both `expected_stock_on_delivery` (after `demand_during_lead_time`) and `expected_stock_after_procurement` (at end of coverage horizon). Urgency thresholds: `IMMEDIATE` (`available <= safety_stock` or `days_remaining < lead_time`), `URGENT` (`< lead_time + 3`), `PLANNED` (`>= lead_time + 3`).
- `GET /api/v1/procurement/recommendations` — Paginated recommendations and active POs (`status`, `facility_id`, `medicine_id`, `urgency`, `run_id`).
- `GET /api/v1/procurement/recommendations/{recommendation_id}` — Single recommendation detail (`404` if missing).
- `GET /api/v1/procurement/summary` — Network procurement counts, recommended units, and estimated cost summary.

## Phase 4B Endpoints (Transfer Lifecycle, Procurement Workflow & Audit Trail)

### Transfer Lifecycle State Machine
`pending` → `approved` → `in_transit` → `completed`  
`pending` → `rejected` (terminal) | `approved` → `cancelled` (terminal)

### Procurement Lifecycle State Machine
`pending` / `recommended` → `approved` → `ordered` → `received`  
`pending` / `recommended` → `rejected` (terminal) | `approved` / `ordered` → `cancelled` (terminal)

### Authorization & Permissions (`Authorization: Bearer <HMAC token>`)
- `admin`: full permissions across all facilities.
- `facility_manager`: `approve`, `reject`, `cancel`, `place-order` (for permitted facilities).
- `inventory_operator`: `dispatch`, `complete`, `place-order`, `receive` (for permitted facilities).
- `viewer`: read-only (`GET /api/v1/audit/transfer/{transfer_id}`); mutations return `403`.
- Unconfigured `AUTH_SECRET_KEY` or missing/invalid tokens return `401`.

### Transfer Workflow Endpoints (`/redistribution/recommendations/{id}/...`)
- `POST /approve` — Approves `pending` transfer without mutating inventory.
- `POST /reject` — Rejects `pending` transfer (requires non-empty `reason`).
- `POST /cancel` — Cancels `approved` transfer (requires `reason`; rejects `completed`/`in_transit`).
- `POST /dispatch` — Requires `idempotency_key`; revalidates stock, batch expiry/quarantine, safety stock, and recipient capacity; deducts donor batch & inventory inside transaction.
- `POST /complete` — Requires `idempotency_key`; credits recipient traceable batch; on partial delivery (`actual_received < dispatched`), requires `discrepancy_reason` and safely reconciles undelivered units back to donor.

### Procurement Workflow Endpoints (`/procurement/recommendations/{id}/...`)
- `POST /approve` — Approves `pending`/`recommended` order without mutating inventory.
- `POST /reject` — Rejects `pending`/`recommended` order (requires `reason`).
- `POST /place-order` — Requires `idempotency_key`; converts `approved` to `ordered` with unique `purchase_order_reference` and supplier (`SIMULATED_UNASSIGNED_SUPPLIER` if omitted).
- `POST /receive` — Requires `idempotency_key`; validates expiry/capacity, supports partial receipt with `discrepancy_reason`, creates traceable batch, and updates inventory atomically.
- `POST /cancel` — Cancels `approved` or `ordered` order (requires `reason`).

### Workflow Audit Endpoint
- `GET /api/v1/audit/transfer/{transfer_id}` — Returns sanitized append-only `workflow_audit_logs` for the transfer.

### Failure, Retry & Transaction Semantics
- Retrying `dispatch`, `complete`, `place-order`, or `receive` with the same `idempotency_key` and identical request returns the cached result without mutating inventory twice.
- Reusing an `idempotency_key` with a different payload/entity returns `409 IDEMPOTENCY_CONFLICT`.
- Standalone MongoDB deployments without replica-set transaction support fail closed with `503 TRANSACTIONS_UNSUPPORTED`.
- All simulated workflow records remain explicitly labeled `SIMULATED`.

## Phase 5A & 5B Endpoints (Read-Only Gemini AI & Hybrid RAG Assistant)

- `POST /api/v1/assistant/chat` (with `/query` compatibility alias) — Authenticated (`admin`, `facility_manager`, `inventory_operator`, `viewer`), rate-limited, read-only Q&A routing across `structured_only`, `rag_only`, `hybrid`, and `policy_refusal`. Enforces facility-level access before any retrieval (`403` on unauthorized facility), combines authoritative MedSupply services with allowlisted document RAG (`local_vector_cosine_dev` or MongoDB Atlas `$vectorSearch`), validates numbers, dates, units, meanings, and document/chunk citations, returns typed `structured_sources`, `document_sources`, `retrieval_metrics`, `rag_status`, and falls back deterministically if Gemini or RAG is unavailable.
- `GET /api/v1/assistant/health` — Reports Gemini and RAG configuration status (`ok` vs `degraded_fallback_only`), generation model, embedding model, active vector backend, and indexed counts without making paid API calls.
- `GET /api/v1/assistant/suggestions` — Returns role- and facility-scoped read-only example questions.
- `GET /api/v1/assistant/rag/status` — Authenticated read-only RAG index inspection (`vector_backend`, `atlas_vector_search_enabled`, `embeddings_configured`, indexed document & active chunk counts).
- `POST /api/v1/assistant/rag/ingest` — `admin`-only incremental ingestion of allowlisted documentation (`doc_ids`, `force_reindex`), skipping unchanged SHA-256 hashes, invalidating stale chunk versions, and rejecting non-allowlisted or secret files.

### Local Gemini & Hybrid RAG Setup
1. Set `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `GEMINI_EMBEDDING_MODEL=gemini-embedding-001`, `GEMINI_EMBEDDING_DIMENSIONALITY=768`, `RAG_VECTOR_BACKEND=auto`, and `AUTH_SECRET_KEY` in `backend/.env`.
2. Ingest allowlisted docs incrementally as `admin` via `POST /api/v1/assistant/rag/ingest` (or `RagIngestionService.ingest_allowlisted()`). Re-running skips unchanged hashes; editing a doc invalidates old chunk versions cleanly.
3. Run backend tests (all Gemini generation and embedding SDK calls mocked in automated tests): `d:\MedSupply\backend\.venv\Scripts\python.exe -m pytest`.

## Planned Endpoints (Phase 5C)

- `GET /api/v1/reports/overview`, `GET /api/v1/reports/audit-logs`, `GET /api/v1/reports/export`
