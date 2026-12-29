# EDXSO AI Content Studio — Production Readiness, Observability & Security

> **Fictional Assessment System** built for **EDXSO — DevSecOps & Product Security Intern (Assignment 1)**.  
> All users (`@fictional.edxso.demo`), prompts, and video generation runs are synthetic test data.

---

## Overview

EDXSO's AI content studio generates product video advertisements taking **30–90 seconds** (1–5 minutes in production) while consuming paid user credits. This repository implements a production-ready asynchronous architecture backed by an immutable credit ledger, reproducible Docker Compose infrastructure, automated origin & operational alerting, and load-tested worker scaling.

### Key Engineering Pillars

1. **Asynchronous Job Queue (`POST /api/generate` → `202 Accepted`):**
   - Decouples HTTP requests from long-running video generation via Redis + Celery (`acks_late=True`, `worker_prefetch_multiplier=1`).
   - `GET /api/jobs/{id}` enforces object-level isolation (returns `404` for jobs owned by another user).
2. **Double-Entry Credit Escrow & Ledger (Adapted from `LedgerSwitch`):**
   - Credit safety patterns are adapted directly from the candidate's [LedgerSwitch](https://github.com/devantaris) payment-switch project:
     - Single transaction reserves 1 credit (`accounts.available → accounts.reserved`), inserts `jobs`, and records a `'reserve'` row in `credit_ledger` guarded by `pg_advisory_xact_lock` on `(user_id, Idempotency-Key)`.
     - Append-only database triggers forbid `UPDATE`, `DELETE`, and `TRUNCATE` on `credit_ledger`.
     - Partial unique index `credit_ledger_one_settlement_per_job` enforces at most one `capture` or `release` per `job_id`, preventing double charging or double refunds across retries and worker crashes.
3. **Crashed-Worker & Broker-Drop Reconciliation (`backend/app/reconciler.py`):**
   - Re-publishes jobs committed to PostgreSQL whose initial Redis enqueue failed.
   - Detects orphaned `running` jobs past `simulated_duration_sec + grace` when no active Celery task is executing them, safely requeuing or releasing credits.
   - Continuously verifies `accounts.reserved` against `credit_ledger` and triggers `CreditLedgerInvariantMismatch` on any drift.
4. **Incident Detection Under 5 Minutes (`probe/` + Prometheus + Grafana):**
   - Lightweight synthetic origin probe inspects live served HTML/JS bundles (`/config.js`, `/app.js`) for accidental `localhost` / `127.0.0.1` leaks and tests the full `/api/auth/login` → `POST /api/generate` → `GET /api/jobs/{id}` journey.
   - Caught a simulated `http://localhost:8000/api` deployment in **70.3 seconds** (well inside the 5-minute SLA).

---

## Quick Start

### Windows (PowerShell)
```powershell
.\scripts\up.ps1       # Generates local .env from .env.example if absent, builds & starts stack
.\scripts\smoke.ps1    # Verifies /config.js origin, /api/health, auth, and idempotent job creation
```

### Linux / macOS
```bash
cp .env.example .env   # Replace all change-me-* placeholders
make up
make smoke
```

### Local Endpoints
- **Studio Web App (Edge):** `http://localhost:8080`
- **Prometheus & Alerts:** `http://127.0.0.1:9090/alerts`
- **Grafana Operations Dashboard:** `http://127.0.0.1:3000` (anonymous read-only Viewer enabled locally)

---

## Repository Structure

```text
├── db/init/001_schema.sql            # PostgreSQL tables, append-only triggers, partial unique indexes
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt              # Pinned Python dependencies
│   └── app/
│       ├── main.py                   # FastAPI app, JSON logging middleware, /metrics
│       ├── auth.py                   # PBKDF2-SHA256 hashing, JWT Bearer auth, RBAC dependencies
│       ├── ledger.py                 # Idempotent reserve, single-settlement capture/release
│       ├── tasks.py                  # Celery worker task with simulated 30-90s render & retries
│       ├── reconciler.py             # 15s orphan/republish loop + queue/worker/invariant metrics
│       └── seed.py                   # Fictional demo & 50 load-test account seeding
├── edge/nginx.conf                   # Reverse proxy, X-Request-Id injection, security headers
├── probe/probe.py                    # Live bundle localhost scanner & synthetic generate probe
├── frontend/                         # Zero-CDN minimalist EDXSO-aligned Studio UI
├── observability/                    # Prometheus config, 8 alert rules, Grafana dashboard + alerts
├── load-tests/                       # k6 50-VU script and measured before/after summaries
├── scripts/                          # up, smoke, deploy, rollback, Part A & alert verification
└── docs/                             # Architecture diagram, runbook, verification evidence
```

---

## Documentation & Evidence

- [System Architecture & Diagram](docs/ARCHITECTURE.md) ([PNG](docs/diagrams/system-architecture.png))
- [Operations, Deployment, Rollback & Reconciliation Runbook](docs/RUNBOOK.md)
- [Part A Verification & Live Evidence](docs/PART_A_VERIFICATION.md)
- [50-User k6 Before/After Load Test Report](docs/LOAD_TEST_REPORT.md)
- [Product Truth (`PRODUCT.md`)](PRODUCT.md) & [Design System (`DESIGN.md`)](DESIGN.md)

---

## AI Tool Usage Disclosure

AI assistance (Gemini / Antigravity coding assistant) was used during scaffolding, documentation drafting, and automated test script generation. Every schema invariant, container build, crash-recovery test (`SIGKILL`), alert-firing timing (`70.3s`), visual capture, and k6 load test was executed and verified directly against the live Docker Compose stack on this workstation.
