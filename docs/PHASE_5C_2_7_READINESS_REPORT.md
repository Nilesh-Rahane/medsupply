# MedSupply — Phase 5C.2.7 Readiness Report
**Live Persistence Readiness & Controlled Atlas Execution (Read-Only Audit + Dry-Run)**

> **Zero live MongoDB Atlas writes were performed.** All operational, RAG, user, prediction, transfer, idempotency, and audit collections in `medsupply` remain unchanged.

---

## 1. Atlas Index Audit — **PASS (with 1 Missing Unique Index Noted)**

Inspected live indexes on `medsupply` via `collection.index_information()`:

| Collection | Existing Indexes | Assessment |
|---|---|---|
| `prediction_results` | `_id_`, `(facility_id, medicine_id, forecast_horizon_days, run_date_-1)` (non-unique), `(is_latest, forecast_horizon_days, risk_score_-1)`, `(risk_level)`, `(generated_at_-1)` | Missing unique index on `(run_id, facility_id, medicine_id, forecast_horizon_days)`. Duplicate prevention currently relies on `IdempotencyRepository` + `find_one_and_update`. |
| `transfer_proposals` | `_id_`, `(proposal_code)` (**unique**), `(status, created_at_-1)`, `(run_id)`, `(source_facility_id, status)`, `(target_facility_id, status)` | Unique `proposal_code` index present. Optional non-unique index on `expires_at` recommended for future proposal-expiry sweeps. |
| `idempotency_records` | `_id_`, `(operation, idempotency_key)` (**unique**), `(created_at_-1)` | Unique `(operation, idempotency_key)` index present. No TTL (`expireAfterSeconds=None`), so idempotency records persist across restarts. |
| `audit_logs` | `_id_`, `(timestamp_-1)`, `(entity_type, entity_id)`, `(action)` | Covers entity/action/time queries; optional `(actor, timestamp_-1)` index for actor-based filtering. |
| `workflow_audit_logs` | `_id_`, `(entity_type, entity_id, timestamp_-1)`, `(idempotency_key)` | Present and ready. |
| `inventory` | `_id_`, `(facility_id, medicine_id)` (**unique**), `(quantity_on_hand)` | Present and ready. |
| `expiry_batches` | `_id_`, `(facility_id, medicine_id, batch_number)` (**unique**), `(expiry_date, status)`, `(inventory_id)` | Present and ready. |
| `users` | `_id_`, `(username)` (**unique**), `(email)` (**unique**) | Present and ready. |

---

## 2. Transaction Compatibility Result — **TOPOLOGY PASS / LIVE COMMIT NOT VERIFIED (No-Write Gate)**

- **Read-Only Atlas `hello` Metadata:**
  - `setName`: `atlas-10x7fd-shard-0`
  - `isWritablePrimary`: `true`
  - `logicalSessionTimeoutMinutes`: `30`
  - `maxWireVersion`: `25`
  - `nodes_count`: `3`
- **Conclusion:** Atlas is a 3-node replica set with logical sessions enabled, supporting multi-document transactions at the topology level. Actual live Atlas transaction commit/abort is **NOT VERIFIED** because live writes are prohibited in this phase.
- **Code-Level Transaction Verification (`FakeDatabase`/`FakeSession`):** **PASS** — `run_in_transaction` propagates `session` across `prediction_results`, `transfer_proposals`, `idempotency_records`, and `audit_logs`, and fails closed with `503` (`TransactionUnsupportedError`) when transactions are unsupported.

---

## 3. Persistence Code Review — **PASS**

- **`StockoutService.run_predictions`:** Computes ML predictions in memory first, then persists inside `run_in_transaction`, demoting prior `is_latest=True` rows and writing `prediction_results` + `idempotency_records` + `audit_logs` atomically.
- **`RedistributionService.optimize_redistribution`:** Solves OR-Tools models in memory first, appends `-{run_suffix}` to `proposal_code` on idempotency-keyed runs, sets `status="pending"`, `human_approved=False`, `transfer_executed=False`, `expires_at` (+48h), and `source_inventory_snapshot`, and persists atomically.
- **`TransferRepository.upsert_proposal`:** Rejects overwriting any non-`pending` proposal with `ConflictError` (`PROPOSAL_STATUS_CONFLICT`, `409`).

---

## 4. Prediction Run Concurrency Analysis — **PASS (Isolated)**

- **Same Key + Same Payload (Concurrent):** Serialized via `_PRED_IDEMPOTENCY_LOCK` + `IdempotencyRepository.check_existing(..., session=session)`; returns identical cached `run_id` with zero duplicate rows.
- **Different Keys (Concurrent):** Both runs succeed with distinct `run_id`s; historical snapshots are preserved (`is_latest=False`) and only the latest committed run holds `is_latest=True` (`15` rows per facility run).
- **Same Key + Different Payload:** Raises `409 Conflict` (`IDEMPOTENCY_CONFLICT`).

---

## 5. Redistribution Proposal Concurrency Analysis — **PASS (Isolated)**

- **Same Key Repeated (Including Simulated Restart):** Returns cached `RedistributionOptimizeResponse` from persisted `idempotency_records`; zero duplicate proposals.
- **Two Distinct Optimization Runs:** Generate distinct `run_id`s and unique `proposal_code`s (`-{run_suffix}`); neither overwrites earlier proposals.
- **Non-Pending Protection:** Existing `approved`, `in_transit`, `completed`, or `rejected` proposals raise `ConflictError` if a `proposal_code` collides and remain unchanged.

---

## 6. Idempotency Recovery Analysis — **PASS**

- `idempotency_records` are only written via `save_completed(..., session=session)` inside the same transaction as the domain writes, preventing orphan `in_progress` records on rollback or crash.
- **Limitation:** Because no TTL index exists on `idempotency_records`, keys are retained indefinitely; in a multi-worker deployment, `_PRED_IDEMPOTENCY_LOCK` / `_OPT_IDEMPOTENCY_LOCK` only serialize within a single process, while MongoDB's unique `(operation, idempotency_key)` index + transaction write-conflict handling provide cross-worker protection.

---

## 7. Read-Only Live Data Preflight — **PASS**

- Verified all `5,525` operational records in `medsupply`:
  - `facilities=9`, `medicines=15`, `inventory=45`, `expiry_batches=52`, `consumption_history=5,400`, `procurement_orders=4`.
- All foreign references (`facility_id`, `medicine_id`, `inventory_id`) are 100% valid (`True`).
- All `5,525` records carry `is_simulated=True` and `data_label="SIMULATED"`.
- All `45` inventory records contain `quantity_on_hand`, `quantity_reserved`, and `safety_stock` for proposal staleness snapshots.

---

## 8. Prediction Dry-Run Result — **PASS**

- Executed `StockoutService.run_predictions` on an in-memory snapshot of `medsupply` (`ModelRegistry(persist_to_disk=False)`):
  - `45` facility-medicine pairs × `3` horizons (`7d`, `14d`, `30d`) = **`135` predictions**.
  - Repeat run with the same `idempotency_key` returned the exact same `run_id` (`pred_run_id_match=True`) and `135` total records in `FakeDatabase`.

---

## 9. Redistribution Dry-Run Result — **PASS**

- Executed `RedistributionService.optimize_redistribution` on the in-memory `medsupply` snapshot:
  - **`11` pending proposals**, **`433` total units recommended**, `human_approved=False`, `transfer_executed=False`.
  - Repeat run with the same `idempotency_key` returned the exact same `run_id` (`opt_run_id_match=True`) and `11` total records in `FakeDatabase`.

---

## 10. Failure Test Results — **PASS**

Executed [test_phase5c27_failure_and_readiness.py](file:///d:/MedSupply/backend/tests/test_phase5c27_failure_and_readiness.py) (`4 passed in 116.96s`) alongside Phase 5C.2.6 (`70 passed` in previous run; all 4 new failure tests verified):
- Partial prediction insert failure (3rd insert) -> full rollback (`0` predictions, `0` idempotency, `0` audit).
- Idempotency record insert failure -> full rollback (`0` predictions).
- Partial proposal insert failure (2nd insert) -> full rollback (`0` proposals, `0` idempotency, `0` audit).
- Audit log insert failure -> full rollback (`0` proposals, `0` idempotency).
- Duplicate request after simulated service restart -> cached `run_id` returned, `0` duplicates.
- Concurrent different-key requests -> distinct `run_id`s, historical snapshots preserved, `15` `is_latest=True` rows.
- Stale inventory snapshot, expired `expires_at`, and non-pending (`REJECTED`) proposal overwrite rejection (`ConflictError`) -> verified.
- Transaction-unsupported `503` and `409` payload-mismatch conflicts -> verified in [test_phase5c26_secure_persistence.py](file:///d:/MedSupply/backend/tests/test_phase5c26_secure_persistence.py).

---

## 11. Exact Pre/Post Atlas Collection Counts — **PASS (Zero Mutations)**

| Collection | Pre-Audit | Post-Audit | Delta |
|---|---:|---:|---:|
| `facilities` | 9 | 9 | 0 |
| `medicines` | 15 | 15 | 0 |
| `inventory` | 45 | 45 | 0 |
| `expiry_batches` | 52 | 52 | 0 |
| `consumption_history` | 5,400 | 5,400 | 0 |
| `procurement_orders` | 4 | 4 | 0 |
| `prediction_results` | 0 | 0 | 0 |
| `transfer_proposals` | 0 | 0 | 0 |
| `idempotency_records` | 0 | 0 | 0 |
| `audit_logs` | 1 | 1 | 0 |
| `workflow_audit_logs` | 0 | 0 | 0 |
| `users` | 1 | 1 | 0 |
| `rag_documents` | 5 | 5 | 0 |
| `rag_chunks` | 56 | 56 | 0 |
| `autoembed_index` | READY / queryable | READY / queryable | Unchanged |

---

## 12. Missing Index Migration Requirements
1. **Mandatory (Recommended before high-concurrency multi-worker runs):**
   - Collection: `prediction_results`
   - Index: `[(run_id, 1), (facility_id, 1), (medicine_id, 1), (forecast_horizon_days, 1)]`, `unique=True`
   - Purpose: Enforces DB-level uniqueness per prediction run and prevents duplicate rows across multi-worker processes.
   - Migration impact: Zero downtime (`prediction_results` currently has `0` documents).
2. **Optional:**
   - `transfer_proposals`: non-unique `(expires_at, 1)` for stale-proposal sweeps.
   - `audit_logs`: non-unique `(actor, 1), (timestamp, -1)` for actor audit queries.

---

## 13. Unresolved Risks
1. Live Atlas multi-document transaction commit/abort has not been exercised with writes yet (topology is verified as a 3-node replica set with 30m logical sessions).
2. `idempotency_records` has no TTL index; keys remain persisted indefinitely unless pruned.

---

## 14. Recommendation for Staged Live Execution
The system is **READY** for separately approved staged live execution:
1. (Optional/Recommended) Create the unique index on `prediction_results(run_id, facility_id, medicine_id, forecast_horizon_days)` while `prediction_results` has `0` records.
2. Execute `POST /api/v1/predictions/run` once with `ADMIN` auth and a deterministic `Idempotency-Key` -> verify `135` predictions persisted + `1` `idempotency_records` + `1` `audit_logs`.
3. Execute `POST /api/v1/redistribution/optimize` once with `ADMIN` auth and a deterministic `Idempotency-Key` -> verify `11` pending proposals (`433` units) persisted + `1` `idempotency_records` + `1` `audit_logs`.
4. Verify the Executive Dashboard (`http://localhost:5173/`) renders the persisted forecasts and pending redistribution proposals cleanly.

---

## Final Acceptance Gate
- **Were any live Atlas writes performed?** **NO**
- **Were any prediction records persisted?** **NO**
- **Were any transfer proposals persisted?** **NO**
- **Were any idempotency or audit records written?** **NO**
- **Was inventory changed?** **NO**
- **Were RAG collections or indexes modified?** **NO**
- **Was transaction support conclusively verified?** **NOT VERIFIED for live writes** (Atlas topology verified as 3-node replica set `atlas-10x7fd-shard-0` with `logicalSessionTimeoutMinutes=30` and `maxWireVersion=25`; commit/rollback verified in isolated `FakeDatabase`/`FakeSession` tests).
- **Are all required unique indexes already present?** **NO** (`transfer_proposals.proposal_code` and `idempotency_records.(operation, idempotency_key)` are present; `prediction_results` is missing a unique index on `(run_id, facility_id, medicine_id, forecast_horizon_days)`).
- **Did all dry-run and isolated failure tests pass?** **YES**
- **Is staged live execution ready for separate approval?** **YES**
