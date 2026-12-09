# MedSupply Database Design (MongoDB)

All records are **SIMULATED** operational supply-chain data. Zero real patient data is stored.

## 1. Collections Overview (9 Collections)

| Collection | Primary Natural Key | Purpose |
|---|---|---|
| `facilities` | `code` (unique) | Hospitals, clinics, and regional depots with coordinates & cold-chain capability |
| `medicines` | `sku` (unique) | Essential medicine catalog, critical flags, cold-chain flags, unit costs, lead times |
| `inventory` | `(facility_id, medicine_id)` (unique) | Aggregated facility × medicine stock, reserved stock, safety stock, reorder point |
| `expiry_batches` | `(facility_id, medicine_id, batch_number)` (unique) | Lot-level quantities, manufacture/expiry dates, batch status |
| `consumption_history` | `(facility_id, medicine_id, date)` (unique) | Daily historical usage records (`units_consumed`, `stockout_occurred`) |
| `prediction_results` | `(facility_id, medicine_id, generated_at)` | Deterministic + ML demand forecasts, days remaining, risk score & drivers |
| `transfer_proposals` | `proposal_code` (unique) | OR-Tools surplus-to-shortage transfer proposals requiring human approval |
| `transfer_executions` | `execution_reference` (unique) | Dispatched/in-transit/completed transfer execution & partial delivery records |
| `procurement_orders` | `po_number` (unique) | Recommended, approved, ordered, and received purchase orders |
| `workflow_audit_logs` | `_id` | Append-only workflow state-transition audit trail (role, actor, idempotency key) |
| `inventory_movements` | `_id` | Append-only stock delta ledger (dispatch out, receipt in, partial reconciliation, PO receipt) |
| `idempotency_records` | `(operation, idempotency_key)` (unique) | Request fingerprint & cached response preventing duplicate mutation retries |
| `audit_logs` | `_id` | Immutable audit trail of seed, inventory, forecast, transfer, and procurement actions |
| `rag_documents` | `doc_id` (unique) | Phase 5B RAG document registry tracking allowlisted docs, SHA-256 `content_hash`, model, and version |
| `rag_chunks` | `chunk_id` (unique) | Heading-aware documentation chunks, `facility_scope` metadata, active flags, and embedding vectors |

## 2. Relationships & Consistency Invariants

- Every `inventory` document references `facility_id` (`facilities._id` string) and `medicine_id` (`medicines._id` string).
- Every `expiry_batches` document references `facility_id`, `medicine_id`, and `inventory_id`.
- **Quantity Invariant:** `inventory.quantity_on_hand >= inventory.quantity_reserved >= 0`, and `available_quantity = quantity_on_hand - quantity_reserved`.
- **Batch Reconciliation:** For any `(facility_id, medicine_id)`, `inventory.quantity_on_hand` equals the sum of `quantity` across active and near-expiry `expiry_batches`.

## 3. Indexes

Initialized reliably by `DatabaseManager.ensure_indexes()` after a verified MongoDB connection:

- `facilities`: unique `code`; compound `(region, type)`
- `medicines`: unique `sku`; compound `(category, is_critical)`
- `inventory`: unique `(facility_id, medicine_id)`; `quantity_on_hand`
- `expiry_batches`: unique `(facility_id, medicine_id, batch_number)`; `(expiry_date, status)`; `inventory_id`
- `consumption_history`: unique `(facility_id, medicine_id, date)`; `date DESC`
- `prediction_results`: `(facility_id, medicine_id, generated_at DESC)`; `risk_level`
- `transfer_proposals`: `(status, created_at DESC)`; `(source_facility_id, status)`; `(target_facility_id, status)`
- `procurement_orders`: unique `po_number`; unique sparse `purchase_order_reference`; `run_id`; `(status, facility_id, medicine_id)`
- `transfer_executions`: unique `execution_reference`; `transfer_id`; `(status, created_at DESC)`
- `workflow_audit_logs`: `(entity_type, entity_id, timestamp DESC)`; `idempotency_key`
- `inventory_movements`: `(facility_id, medicine_id, created_at DESC)`; `(entity_type, entity_id)`; `execution_reference`
- `idempotency_records`: unique `(operation, idempotency_key)`; `created_at DESC`
- `audit_logs`: `timestamp DESC`; `(entity_type, entity_id)`; `action`
- `rag_documents`: unique `doc_id`; `content_hash`
- `rag_chunks`: unique `chunk_id`; `(doc_id, is_active)`; `(doc_name, is_active)`; `(facility_scope, is_active)` (plus Atlas Vector Search index `autoembed_index` on `embedding` with `768` dimensions, `cosine` similarity, and `is_active` / `facility_scope` filters)
