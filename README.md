# FinSpark Orchestrator

**FinSpark Orchestrator** is an enterprise-style **integration orchestration platform** demo. It takes business requirements (uploaded documents), parses them into structured services and fields, **automatically selects one adapter per service** (no manual pick as the primary path), generates **tenant-isolated integration configs** with per-service auth and mappings, runs **simulations** with detailed pass/fail checks, and records **immutable audit events**.

The design targets the narrative you would present in a demo or judge review: faster onboarding, fewer configuration mistakes, and clearer governance through document-first orchestration and optional human overrides.
 
## What the platform does (high level)

1. **Requirement parsing** — Upload a document; the backend extracts **services** (auth, KYC, bureau, payment, fraud, GST, open banking, notification, inventory, scheduling, etc.), optional vs mandatory intent, **per-service auth hints**, **version hints** (e.g. `v2`), **SLA** (timeout / response-time phrases), **pseudo endpoints** when no HTTP routes are listed, and **fields**: legacy labels (PAN, Name, DOB) plus **BRD entity fields** (e.g. `user_id`, `customer_id`, `amount`, `email`, `date_of_birth`, `id_number`) via keyword + regex heuristics, merged with optional **Gemini** extraction when `AI_MODE=live`.
2. **Integration registry** — Pre-seeded adapters with versions, schemas, and hooks; matching and selection are **deterministic** and scored.
3. **Auto-configuration** — One YAML bundle per generated config: each **service** is an independent block (`adapter`, `version`, `auth`, `field_mappings`). **Overrides** are optional (UI or API).
4. **Simulation & testing** — Runs structured checks on the latest config snapshot: required fields mapped, auth validity, SLA hooks, retry hooks, and more; results are **pass/fail with reasons**, not only a happy path.
5. **Governance** — RBAC, snapshots, diff between versions, audit log, and **orchestrator** that prefers **parsed document context** over free-form chat text.

---

## Architecture

| Component | Role |
|-----------|------|
| **frontend** | React + Vite + TanStack Query; pages for upload, registry, config builder, simulation, orchestrator, audit. |
| **backend** | FastAPI (Python): auth, documents, registry, configs, simulations, orchestrator, audit, vault proxy. |
| **postgres** | Primary persistence (tenants, users, documents, adapters, configs, snapshots, simulations, audits). |
| **redis** | Celery broker and caching hooks. |
| **worker** | Celery worker (same backend image) for async tasks. |
| **vault-service** | Separate microservice for encrypting/decrypting secrets referenced by integrations. |

```mermaid
flowchart LR
  subgraph client [Browser]
    FE[Frontend]
  end
  subgraph stack [Docker Compose]
    API[Backend API]
    DB[(PostgreSQL)]
    R[Redis]
    W[Celery Worker]
    V[Vault Service]
  end
  FE -->|API + WebSocket| API
  API --> DB
  API --> W
  W --> R
  API --> V
```

---

## Core product logic (for demos)

### Document-first orchestration

- **Source of truth** is the **parsed document** (`parsed_json` on the `Document` record). The orchestrator chat and config flows **trust that first**; user prompts are secondary hints for actions (e.g. deploy, simulate), not a replacement for structured requirements.
- Parsing produces a **service-scoped** output (intent mandatory/optional, evidence fields, auth type per service, SLA hints, suggested **output** fields, and a **dependency-aware workflow** order: e.g. auth → identity → payment → fraud → notification). This avoids full-sentence hallucination and enables deterministic per-service configuration.

### BRD field extraction and mapping

- **Nouns / tables → fields:** Regex and label patterns add snake_case fields such as `user_id`, `customer_id`, `amount`, `email`, `phone_number`, `date_of_birth`, `id_number`, alongside PAN / Name / DOB normalization.
- **Verbs / phrases → services:** Keyword maps detect authentication, KYC, payments, fraud, notifications, inventory, scheduling, etc.
- **Field mappings:** Document fields are **mapped to each adapter’s `input_schema.fields`** (e.g. `user_id` → `customer_id`, `DOB` → `date_of_birth`) via `services/config/field_mapper.py`.
- **Registry:** On every API startup, missing adapters are added idempotently (`ensure_registry_adapters`), including **Auth Identity**, **Notification Gateway**, **Inventory Catalog**, and **Scheduling Core** alongside the original fintech adapters.

### Config validation before generation

- **`POST /configs/generate`** returns **422** if any **mandatory** service still has **unmapped required adapter fields** after mapping — the response includes `field_issues` (with **`reason`**, **`remediation`**, and missing field names) so you can fix the BRD or mappings before a bundle is persisted.
- **`skip_optional_with_gaps`** (default **true**): optional services that still have schema gaps are **omitted** from the bundle (`skipped_optional_services` in the response) instead of blocking the whole request.
- The **orchestrator** returns `action: validation_failed` for mandatory gaps only; optional gaps are skipped when building `adapters_json`.
- **`GET /documents/{id}`** returns full `parsed_json` including **`workflow_dag`** (nodes + edges + `ordered_steps`) and **`data_flow`** hints for cross-service propagation.
- Generated YAML includes optional top-level **`data_flow`** and **`workflow_dag`** when present on the document.
- **Field mapping** uses **alias rules first**, then **RapidFuzz semantic similarity** (score + `match_method`) with greedy unique target assignment.
- **Suggest** responses include **`ranked_alternatives`** (top N adapters by the same score as auto-pick) for transparency.

### Per-service auth (not one global auth)

- During parsing, auth is inferred **in context of each service** where possible (`services[].auth_type`) and summarized at document level (`auth_types`).
- During config generation, each service block in the generated YAML includes **`auth`** (e.g. `{ type: oauth2 }`) when known.

### Adapter selection (automatic, one winner per service)

For each required service type (`kyc`, `bureau`, `fraud`, …):

1. Collect all adapters whose inferred type matches the service.
2. **Score** candidates: field coverage (document fields vs adapter input schema), **auth compatibility** (adapters that declare `auth_types` in `default_config_template` must match; mismatches are disqualified), version freshness (latest non-deprecated).
3. **Pick the single highest score**; ties break deterministically on `adapter_id`.

The UI shows **Suggested Adapter Bundle** (auto). Dropdowns are **optional overrides only**, not the default workflow.

### Version selection (rule-driven)

1. If the document suggests a version (e.g. `v2` in a service line) and the adapter supports it and it is not deprecated → **use it**.
2. Else → **latest non-deprecated** (numeric-aware ordering for `v1`, `v2`, …).
3. Else → fallback to latest supported.

### Optional vs mandatory services

- Config generation accepts **`include_optional`** (default `false`).
- **Mandatory** services are always included in the bundle.
- **Optional** services are included only when **Include optional services** is enabled in the UI (or the same flag in the API).

### Config structure (per-service blocks)

Generated YAML is **not** a single global mapping table only. Each entry under `configs[]` is scoped to one service and includes adapter identity, version, auth, required fields, and **that service’s** field mappings.

### Simulation realism

Simulations read the **latest snapshot YAML** and run checks such as:

- **required_fields_mapped** — required adapter inputs have mapping targets.
- **auth_type_valid** — declared auth is compatible with the adapter template when both sides specify types.
- **timeout_behavior** / **retry_logic** — SLA `timeout_ms` and retry hooks.
- **workflow_valid** — at least one integration step exists.
- **field_coverage_non_empty** — schemas that require inputs are not left with zero mappings when fields are mandatory.

There is **no random injected failure** in the mock step; failures are driven by these checks. Each run includes **`human_message`** and **`failure_reason`** for clear UI/API copy. The orchestrator sets **`simulation_status`** from the result and **does not** claim success when `summary` is `fail`.

### Orchestrator execution (match + simulate)

The `/orchestrator/chat` endpoint is document-driven:

- It uses the **parsed document services** for adapter matching + version selection.
- If mandatory fields are still unmapped for mandatory services, it returns **`validation_failed`** and **does not** create a config.
- If the user message includes `simulate`, it will **create a config snapshot** (`config_generated`) and then **run simulation** (`simulation_requested`).
- The response includes an **execution trace** in `action_result.steps`, `config_id` / `simulation_id`, and **`simulation_status`** / **`human_message`** aligned with the real pass/fail outcome.

---

## Tech stack

- **Backend:** Python 3, FastAPI, SQLAlchemy, Pydantic, Celery, Redis, PyYAML, RapidFuzz (adapter fuzzy matching in registry).
- **Frontend:** TypeScript, React, Vite, TanStack Query, Axios, Zustand (persisted auth).
- **Infra:** Docker Compose, PostgreSQL 15, Redis 7.

---

## Prerequisites

- **Docker** and **Docker Compose** (recommended), or run services locally with Python 3.11+, Node 18+, PostgreSQL, and Redis.

---

## Configuration

Copy `.env.example` to `.env` and adjust values.

| Variable | Purpose |
|----------|---------|
| `JWT_SECRET` | Signing key for JWT access tokens (required in production). |
| `VAULT_MASTER_KEY` | Base64 key for the vault microservice encryption. |
| `DATABASE_URL` | SQLAlchemy URL for PostgreSQL (default matches compose credentials). |
| `GEMINI_API_KEY` | Optional; only used when `AI_MODE=live`. |
| `GEMINI_MODEL` | Gemini model name (default `gemini-1.5-flash`). |
| `AI_MODE` | `fallback` (deterministic local parser) or `live` (Gemini when key is set). |

**Frontend (build-time):** `VITE_API_BASE_URL` points to the API (default `http://localhost:8000` in Docker).

---

## Quick start (Docker Compose)

1. Copy environment file:

   ```bash
   cp .env.example .env
   ```

2. Set `JWT_SECRET` and `VAULT_MASTER_KEY` to strong values (do not commit real secrets).

3. Start the stack:

   ```bash
   docker compose up --build
   ```

4. Open:

   - **Frontend:** [http://localhost:5173](http://localhost:5173)
   - **API docs (Swagger):** [http://localhost:8000/docs](http://localhost:8000/docs)
   - **Vault health:** [http://localhost:8001/health](http://localhost:8001/health) (when vault-service is up)

---

## Demo credentials (seed data)

| Email | Password | Role |
|-------|----------|------|
| `admin@hdfc.com` | `admin123` | admin |
| `analyst@bajaj.com` | `admin123` | analyst |

Use these to log in, upload a document, generate a config, then run a simulation on the selected config.

---

## API overview (main routes)

Authentication uses OAuth2 password flow (`POST /auth/login`); send `Authorization: Bearer <token>` on subsequent requests.

| Area | Prefix | Notes |
|------|--------|--------|
| Auth | `/auth` | Login, token issuance. |
| Tenants | `/tenants` | Dashboard-style tenant info. |
| Documents | `/documents` | Upload, list; parsing enriches services and fields. |
| Registry | `/registry` | List/create adapters; `GET /registry/match/{document_id}` for fuzzy matches. |
| Configs | `/configs` | `POST /configs/generate`, `GET /configs/suggest/{document_id}`, snapshots, diff, approve, deploy, rollback. |
| Simulations | `/simulations` | Run against a config; compare adapter versions. |
| Orchestrator | `/orchestrator` | Chat with document context; can match + simulate (auto config + simulation execution). |
| Audit | `/audit` | Immutable audit log entries. |
| Vault | `/vault` | Store/retrieve secrets via vault-service. |

**WebSocket:** `ws://localhost:8000/ws/simulations/{tenant_id}` — live list of recent simulation runs for the tenant.

---

## Frontend routes (UI map)

| Route | Purpose |
|-------|---------|
| Dashboard | Overview and navigation. |
| Document Upload | Upload BRD/requirements; select document for downstream steps. |
| Registry | Browse adapters. |
| Config Builder | **Auto-suggested** adapters per service; optional overrides; optional include optional services; generate YAML, approve, deploy, vault, diff. |
| Simulation Runner | Run simulation; compare versions. |
| Orchestrator | Document-driven execution trace; can match + simulate (config_generated + simulation_requested). |
| Audit Log | Governance trail. |

---

## Local development (without Docker for app code)

If you already have Postgres and Redis:

1. Create a virtualenv, install `backend/requirements.txt`, set `DATABASE_URL` and run migrations implicitly via `create_all` on startup (or manage migrations if you add Alembic).
2. Start Redis and run Celery worker from the `backend` package.
3. In `frontend`, run `npm install` and `npm run dev` with `VITE_API_BASE_URL` pointing at your API.

The Docker Compose file remains the supported path for a full demo.

---

## Business impact (demo narrative)

| Theme | How the demo supports it |
|-------|---------------------------|
| **Shorter implementation cycles** | From document → parsed services → one adapter per service → generated YAML in one flow. |
| **Lower configuration defect rate** | Deterministic selection, per-service auth and mappings, simulation checks before deploy. |
| **Faster client onboarding** | Same pipeline for any tenant; tenant isolation in data model. |
| **Integration governance** | Audit log, snapshots, diff, RBAC, optional human overrides only where needed. |

---

## Repository layout

```
wdym/
├── backend/          # FastAPI app, services, routers, seed data
├── frontend/       # Vite + React UI
├── vault-service/  # Encryption microservice
├── docker-compose.yml
├── .env.example
└── README.md
```

---

## License / status

This repository is a **demonstration / prototype** platform. Harden production deployments with TLS, secrets management, rate limiting, migrations, and full test coverage.
