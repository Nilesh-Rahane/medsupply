# MedSupply Architecture

**Brand & Tagline:** MedSupply — *Predict. Plan. Prevent.*  
**Scope:** Simulated AI-powered healthcare supply-chain decision-support platform (not a clinical diagnosis or treatment system).

## 1. Architectural Pattern: Modular Monolith

MedSupply is structured as a single deployable backend modular monolith paired with a React SPA frontend. Unidirectional dependencies prevent circular coupling and keep deterministic calculations isolated from generative AI:

```text
Presentation Layer (frontend/src)
        │ REST JSON (/api/v1)
        ▼
API Layer (backend/app/api/v1)
        │ Pydantic v2 validation
        ▼
Business Services Layer (backend/app/services)
   ├── ML Layer (backend/app/ml) — Scikit-learn / Pandas / NumPy
   ├── Optimization Layer (backend/app/optimization) — Google OR-Tools
   └── AI Integration Layer (backend/app/ai) — Google Gemini API (read-only narrator)
        │
        ▼
Repository Layer (backend/app/repositories) — PyMongo DAOs
        │
        ▼
Database Layer (MongoDB Atlas — 9 Collections)
```

## 2. Layer Responsibilities

- **Presentation Layer (`frontend/`):** React 18, Vite, Tailwind CSS (dark navy / electric blue / cyan semantic theme), React Router, Axios (with normalized error interceptor), Recharts, Leaflet, Lucide icons.
- **API Layer (`app/api/v1/`):** FastAPI routers, request/query validation via Pydantic v2, HTTP status mapping, and centralized error formatting.
- **Core Infrastructure (`app/core/`):**
  - `config.py`: `Settings` (`pydantic-settings`) resolving `backend/.env` via absolute path.
  - `database.py`: `DatabaseManager` managing PyMongo `MongoClient`, `ping()`, lazy/retried index creation across all 9 collections, and structured error logging.
  - `exceptions.py`: `AppError`, `NotFoundError`, `ValidationDomainError`, and centralized exception handlers.
  - `logging.py`: Structured JSON logging that preserves Uvicorn server handlers.
- **Business Services (`app/services/`):** Deterministic supply-chain rules (`SeedService`, `AuditService`, `InventoryService`, and upcoming Phase 2–4 services). All stock math, FEFO invariants, shortage metrics, and transfer/procurement quantities are computed deterministically here.
- **Repositories (`app/repositories/`):** Pure PyMongo CRUD, parameterized queries, pagination, and centralized ObjectId/string normalization (`base.py`).
- **ML / Optimization / AI (`app/ml/`, `app/optimization/`, `app/ai/`):** Isolated engines invoked by services. Gemini explains verified backend payloads and flags uncertainty; it never computes or mutates inventory quantities.

## 3. Security, Lifecycle & Engineering Controls

- Environment secrets stored exclusively in `.env` (never committed; `.env.example` templates provided).
- Strict Pydantic v2 validation on all inputs and domain invariants (non-negative stock, valid expiry dates, verified facility/medicine references).
- **Principal Authentication & Facility-Scoped RBAC (`app/core/auth.py`):**
  - Workflow mutation endpoints (`/approve`, `/reject`, `/cancel`, `/dispatch`, `/complete`, `/place-order`, `/receive`) and `/audit/transfer/{id}` verify HMAC-SHA256 bearer tokens using `AUTH_SECRET_KEY`.
  - Caller identity (`actor_id`, `actor_role`, `allowed_facility_ids`) is derived strictly from the verified token — never trusted from request bodies.
  - Roles: `admin`, `facility_manager`, `inventory_operator`, `viewer` (read-only). Missing `AUTH_SECRET_KEY` or missing/invalid tokens fail closed with `401 UNAUTHORIZED`.
- **Transactions, Optimistic Concurrency & Idempotency (`app/core/transactions.py`):**
  - Multi-document inventory mutations (`dispatch`, `complete`, `place-order`, `receive`) execute inside MongoDB transactions (`session.start_transaction()`) on replica sets / Atlas, and fail safely (`503 TRANSACTIONS_UNSUPPORTED`) on standalone MongoDB instances without replica sets rather than silently performing non-atomic updates.
  - Optimistic concurrency (`version` CAS checks) prevents lost updates under concurrent modifications (`409 VERSION_CONFLICT`).
  - Idempotency keys (`idempotency_records`) prevent duplicate inventory mutations on retries and return `409 IDEMPOTENCY_CONFLICT` if a key is reused with different parameters.
- **Immutable Audit & Movement Trails:** `workflow_audit_logs` and `inventory_movements` record append-only transitions and stock deltas with `data_label="SIMULATED"`.
- **Read-Only Data-Grounded Hybrid RAG Architecture (`app/ai/` & `app/ai/rag/`):**
  - Pipeline: `Auth & Facility RBAC → Intent & Retrieval Routing (structured_only / rag_only / hybrid / policy_refusal) → Coordinated Authorized Structured Retrieval + Hybrid Vector/Lexical Document RAG → ContextBuilder (delimited VERIFIED_MEDSUPPLY_DATA_JSON + UNTRUSTED_RAG_DOCUMENT_CHUNKS) → Async GeminiClient → ResponseValidator (numeric, date, unit, meaning, & citation checks)`.
  - **Source Separation:** Operational metrics, stock quantities, expiry dates, forecasts, transfers, and orders come strictly from deterministic MedSupply services (`InventoryAnalyticsService`, `StockoutService`, `ExpiryIntelligenceService`, `SurplusDetectionService`, `RedistributionService`, `ProcurementService`). Document RAG provides system formulas, thresholds, constraints, and policy explanations only from a strict documentation allowlist (`docs/*.md`), never substituting documentation numbers for live stock.
  - **Vector Backend Transparency:** Uses MongoDB Atlas `$vectorSearch` when configured on Atlas (`RAG_VECTOR_BACKEND=atlas` or `mongodb+srv://`), and uses `local_vector_cosine_dev` (in-process NumPy cosine similarity over MongoDB-stored embeddings) on standalone MongoDB / `FakeDatabase`. If embeddings or vector storage fail, retrieval degrades explicitly (`degraded_embeddings_unavailable` / `degraded_vector_store_unavailable`) rather than masquerading keyword search as vector RAG.
  - Gemini and RAG have **zero** direct MongoDB query/write access, zero tool execution, and never mutate workflows; requests to mutate stock or approve/execute workflows are blocked deterministically.
  - When Gemini is unconfigured, timed out, or unavailable, `AssistantService` returns a deterministic grounded summary so the rest of MedSupply continues operating normally.
- CORS restricted to configured origins.
