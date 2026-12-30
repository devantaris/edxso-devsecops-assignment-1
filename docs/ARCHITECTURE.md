# How the System Works (Part A Architecture)

Instead of making the user's browser wait 1–5 minutes for a video render, we split the job into small, safe steps across containers. The credit rules here come straight from my **LedgerSwitch** project: *never trust app memory when money or credits are moving - let the database enforce the rules.*

---

## Big picture

```mermaid
flowchart LR
    U["Browser<br/>Studio UI (:8080)"] --> EDGE["Nginx Edge<br/>Static UI + /api proxy"]
    EDGE --> API["FastAPI (:8000)<br/>Auth + Credit Escrow"]
    API --> DB[("PostgreSQL 16<br/>accounts · jobs · credit_ledger")]
    API --> REDIS[("Redis 7<br/>Job Queue")]
    REDIS --> WORKER["Celery Workers<br/>30–90s render + retries"]
    WORKER --> DB
    RECON["Reconciler (15s)<br/>Fixes crashed/missed jobs"] --> DB
    RECON --> REDIS
    PROBE["Origin Probe (20s)<br/>Checks for localhost leaks"] --> EDGE
    PROM["Prometheus (:9090)"] --> API
    PROM --> RECON
    PROM --> PROBE
    GRAF["Grafana (:3000)"] --> PROM
```

Visual diagram: [system-architecture.png](diagrams/system-architecture.png)

---

## Step-by-step: what happens to one video job

### Step 1: The browser sends `/api/generate` (and gets a `202` right away)
1. Nginx forwards `/api/generate` to FastAPI with a tracking `X-Request-Id`.
2. FastAPI requires an `Idempotency-Key` header. It takes a Postgres advisory lock on `(user_id, idempotency_key)` so two fast clicks cannot create two charges.
3. In **one Postgres transaction**, it moves `1` credit from `available` to `reserved`, creates the job row (`queued`), and appends a `'reserve'` row in `credit_ledger`.
4. After commit, FastAPI pushes the job ID to Redis and immediately responds **`202 Accepted`**. If you send the same `Idempotency-Key` again, it simply returns the same `job_id` without touching credits.

### Step 2: A worker picks up the job cleanly
- Celery workers run with `worker_prefetch_multiplier=1` and `acks_late=True`, so a slow or crashed worker doesn't hoard queued tasks in RAM.
- While rendering, if a temporary error happens (`attempts < 3`), the job retries with backoff and the credit stays safely in `reserved`.
- If it succeeds, one DB transaction marks the job `succeeded`, lowers `reserved`, and appends a `'capture'` row.
- If it fails all 3 attempts, one DB transaction marks it `failed`, returns the credit to `available`, and appends a `'release'` row.

### Step 3: Why a double-charge is impossible at the database level
Application bugs can happen, so `db/init/001_schema.sql` locks down `credit_ledger` directly:
- Triggers block any `UPDATE`, `DELETE`, or `TRUNCATE` on `credit_ledger`.
- Partial unique indexes allow at most **one** `'reserve'` and **one** settlement (`'capture'` or `'release'`) per `job_id`.

### Step 4: What if Postgres commits, Redis fails, or a worker gets killed mid-job?
A lightweight loop ([reconciler.py](../backend/app/reconciler.py)) runs every 15 seconds:
- **Committed in Postgres, never reached Redis:** pushes it to Redis again.
- **Worker died (`SIGKILL`) mid-render:** sees a `running` job older than `simulated_duration_sec + grace` with no active worker holding it, and safely re-queues it (or refunds after 3 failed attempts).
- **Ledger check:** compares `accounts.reserved` against open ledger rows. If anything disagrees, it raises an alert (`CreditLedgerInvariantMismatch`) instead of guessing a fix.

---

## Network isolation (keeping Postgres & Redis private)

- **`internal` network (`internal: true`):** holds Postgres and Redis with **zero host ports** and no internet access.
- **`app_net` bridge:** connects Edge, API, Probe, Reconciler, Prometheus, and Grafana.
- **Single public door:** users only talk to `edge` on `:8080`, using relative `/api` paths configured in `frontend/config.js`.
