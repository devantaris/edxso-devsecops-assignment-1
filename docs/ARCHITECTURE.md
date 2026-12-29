# EDXSO AI Content Studio — System Architecture (Part A)

This document defines the production-readiness architecture for the fictional **EDXSO AI Content Studio** demo. Credit reservation and ledger invariants are adapted from the candidate's **LedgerSwitch** payment-switch design (`LedgerSwitch` — double-entry append-only ledger + idempotent settlement).

---

## System Architecture Diagram

```mermaid
flowchart LR
    U["User / Browser<br/>Static Studio UI + JWT Auth"] -->|HTTPS / HTTP :8080| EDGE["Edge Proxy (Nginx)<br/>X-Request-Id · Security Headers<br/>Static Bundle + /api Proxy"]

    EDGE -->|Relative /api/*| API["Application API (FastAPI)<br/>Auth · Validation · Idempotency-Key<br/>JSON Logs + /metrics"]

    API -->|Atomic Reserve + Job Insert| DB[("PostgreSQL 16<br/>users · accounts · jobs<br/>append-only credit_ledger")]
    API -->|Enqueue Job ID| REDIS[("Redis 7<br/>Celery Broker<br/>Internal Network")]

    REDIS -->|Prefetch=1, acks_late=True| WORKER["Video Worker Pool (Celery)<br/>30–90s Simulated Render<br/>Safe Retries + Capture/Release"]
    WORKER -->|Capture / Release Credit| DB

    RECON["Reconciler Service<br/>30s/15s Loop + :9101 /metrics<br/>Orphan Recovery & Invariant Check"] --> DB
    RECON --> REDIS

    PROBE["Synthetic Origin Probe<br/>Checks Live Bundle for localhost<br/>Runs /api/generate + :9102 /metrics"] --> EDGE

    PROM["Prometheus (:9090)<br/>Scrapes API, Reconciler, Probe<br/>Evaluates Alert Rules every 15s"] --> API
    PROM --> RECON
    PROM --> PROBE
    GRAF["Grafana (:3000)<br/>Live Ops Dashboard + Firing Alerts"] --> PROM
```

---

## Request & Credit Lifecycle

1. **Immediate Async Acceptance (`POST /api/generate`):**
   - Client sends `Idempotency-Key` + product brief JSON.
   - API acquires a transaction-scoped advisory lock on `(user_id, idempotency_key)` to serialize duplicate bursts.
   - Within one database transaction: decrements `accounts.available`, increments `accounts.reserved`, inserts `jobs` (`status = 'queued'`), and inserts a `'reserve'` row into `credit_ledger`.
   - After commit, API publishes the task ID to Redis via Celery and immediately returns `202 Accepted` with `job_id`.
2. **Worker Processing (`backend/app/tasks.py`):**
   - Celery workers run with `worker_prefetch_multiplier=1` and `task_acks_late=True`.
   - Simulated rendering sleeps 30–90s (configurable for tests).
   - **Success:** atomically sets `status = 'succeeded'`, decrements `accounts.reserved`, and inserts a `'capture'` row into `credit_ledger`.
   - **Transient failure:** sets `status = 'queued'` and retries with exponential backoff without touching credits.
   - **Final failure:** atomically sets `status = 'failed'`, decrements `accounts.reserved`, increments `accounts.available`, and inserts a `'release'` row.
3. **Database Guarantees Against Double-Charging:**
   - Append-only triggers on `credit_ledger` reject `UPDATE`, `DELETE`, and `TRUNCATE`.
   - Partial unique index `credit_ledger_one_settlement_per_job` enforces at most one `capture` or `release` row per `job_id`.
4. **Crashed-Worker & Broker-Drop Reconciliation (`backend/app/reconciler.py`):**
   - Re-publishes jobs committed in Postgres whose initial Redis enqueue failed.
   - Detects `running` jobs whose age exceeds `simulated_duration_sec + JOB_STALE_GRACE_SEC` and that have no active Celery worker executing them; either re-queues (when attempts remain) or safely releases credits.
   - Verifies `accounts.reserved` equals open ledger reserves (`credit_ledger_invariant_mismatch`).

---

## Network & Trust Boundaries (Part A Baseline)

- **`internal` Docker network (`internal: true`):** Only `postgres`, `redis`, `seed`, `api`, `worker`, and `reconciler` attach here. Postgres and Redis expose no host ports.
- **`app_net` Docker bridge:** Connects `edge`, `api`, `probe`, `reconciler`, `prometheus`, and `grafana`.
- **Single public app entrypoint:** `edge` (`localhost:8080`) serves the frontend and proxies `/api/*` using relative origins (`/api`), eliminating hardcoded `localhost:8000` calls.
