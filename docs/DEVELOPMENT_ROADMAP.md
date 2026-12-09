# MedSupply Development Roadmap

## Phase 1 — Backend Foundation & Data Initialization (Current)
- Isolated `backend/.venv` and `frontend/node_modules` setup.
- Core config (`.env` absolute path), resilient MongoDB connection & index bootstrap, Uvicorn-compatible JSON logging, centralized exception handlers, and Axios error interceptor.
- All 9 Pydantic v2 domain schemas and 9 PyMongo repositories (`base.py` + collection DAOs).
- Reproducible, idempotent `SeedService` (9 facilities, 15 medicines, 120-day consumption history, multi-batch expiry data, Scenario A/B/C shortages & surpluses, incoming procurement orders).
- `AuditService`, `InventoryService`, and Phase 1 API endpoints (`/health`, `/admin/seed`, `/facilities`, `/medicines`, `/inventory`, `/inventory/{facility_id}`).
- Comprehensive `pytest` suite (with mocked DB fixtures) + `npm run build` verification.

## Phase 2 — Executive Dashboard, Facility & Inventory Workflows
- `DashboardService`, `FacilityService`, `MedicineService`, FEFO batch deduction & batch receipt endpoints.
- Live Dashboard KPIs, Leaflet facility map, Facilities directory/drawer, and Inventory & Batch management UI.

## Phase 3 — Predictive Stockout & Expiry Intelligence
- Pandas/NumPy/Scikit-learn `DemandForecaster` + `StockoutService` + `ExpiryService`.
- Forecast charts (Recharts) and Expiry horizon buckets UI.

## Phase 4 — OR-Tools Redistribution, Procurement & Secure Workflows (Completed)
- Google OR-Tools `RedistributionOptimizer` + `ProcurementService` + RBAC approval/dispatch/completion/receipt workflows, transactions, idempotency, and audit logs.

## Phase 5A & 5A.1 — Read-Only Gemini AI Assistant & Grounding Audit (Completed)
- Async `GeminiClient` (`google-genai` / `gemini-4-hydrogen`), `ContextBuilder` (RBAC facility-scoped read-only retrieval), prompt-injection defense, hardened `ResponseValidator`, sliding-window rate limiter, deterministic fallback, and `AssistantPage` React UI.

## Phase 5B — Hybrid RAG + Structured Data Intelligence Engine (Completed)
- Allowlisted Markdown ingestion (`INTELLIGENCE_ENGINE.md`, `ARCHITECTURE.md`, `API_DESIGN.md`, `DATABASE_DESIGN.md`, `DEVELOPMENT_ROADMAP.md`), heading-aware chunking, SHA-256 incremental hashing, Gemini embeddings (`gemini-embedding-001` via `client.aio.models.embed_content`), MongoDB vector storage (`atlas_vector_search` / explicit `local_vector_cosine_dev`), hybrid vector+lexical retrieval with RBAC `facility_scope`, typed `structured_sources` + `document_sources` citations, `/assistant/rag/status` & `/assistant/rag/ingest` endpoints, and updated `AssistantPage` citation badges.

## Phase 5C — Full Executive Dashboard, Reports & Interactive UI (Next)
- Live Dashboard KPIs, Leaflet network map, Recharts analytics, Reports/Audit viewer, and CSV/JSON exports.
