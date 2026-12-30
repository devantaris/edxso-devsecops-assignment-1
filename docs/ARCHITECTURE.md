# Architecture and Design Choices (Part A)

Instead of making the user's browser wait 1-5 minutes for a render, I split job submission, credit escrow, background execution, and crash recovery across separate steps. Every credit rule comes directly from my **LedgerSwitch** project: keep the source of truth inside Postgres transactions and database constraints rather than application memory.

Diagram: [system-architecture.png](diagrams/system-architecture.png)

---

## Step 1: Request accepted immediately (`POST /api/generate` -> `202 Accepted`)

When a creator submits a brief, Nginx forwards `/api/generate` to FastAPI with a unique `X-Request-Id` header so logs can be traced across services.

FastAPI requires an `Idempotency-Key` header. First it takes a transaction-scoped advisory lock (`pg_advisory_xact_lock`) on `(user_id, idempotency_key)` so double-clicks or parallel retries cannot race into two charges. Inside one database transaction it moves `1` credit from `accounts.available` to `accounts.reserved`, inserts the job (`status = 'queued'`), and writes a `'reserve'` row into `credit_ledger`. After commit, it pushes the job ID onto Redis and returns `202 Accepted`. Re-sending the same key returns the original `job_id` without reserving another credit.

## Step 2: Background worker renders and settles (`backend/app/tasks.py`)

Celery workers run with `worker_prefetch_multiplier=1` and `acks_late=True` so one worker never hoards queued tasks in memory.

- On a temporary error (`attempts < 3`), the worker sets the job back to `queued` and retries with exponential backoff. The credit stays in `reserved` and nothing is touched in `credit_ledger`.
- On success, one transaction marks the job `succeeded`, decreases `accounts.reserved`, and writes one `'capture'` row.
- After 3 failed attempts, one transaction marks the job `failed`, moves the credit back to `available`, and writes one `'release'` row.

## Step 3: Database constraints stop double-charging

Application code can have bugs, so `db/init/001_schema.sql` blocks double settlement at the schema level:

- Triggers on `credit_ledger` reject any `UPDATE`, `DELETE`, or `TRUNCATE`.
- Partial unique indexes allow at most one `'reserve'` row and one settlement (`'capture'` or `'release'`) per `job_id`.
- Final updates also check `attempts` so a slow worker waking up after a timeout cannot overwrite a newer state.

## Step 4: Middle-ground crash recovery (`backend/app/reconciler.py`)

Instead of building a complex distributed heartbeat protocol or trusting Celery `acks_late` by itself, I went with a practical middle ground: a lightweight reconciler loop running every 15 seconds.

1. If Postgres committed a queued job (`enqueued_at IS NULL`) and Redis dropped the push, the reconciler re-publishes it.
2. If a worker is killed mid-render (`SIGKILL`), the reconciler looks for `running` jobs older than `simulated_duration_sec + grace` whose `job_id` is absent from live Celery `inspect().active()`. When retries remain, it assigns a fresh task ID and re-queues the job; otherwise it fails it and releases the credit.
3. If queued jobs exceed their max age (1 hour default), it fails and refunds them.
4. It checks `accounts.reserved` against open ledger entries and raises `CreditLedgerInvariantMismatch` instead of guessing an automatic balance fix.

Tradeoff: recovery depends on the 15s polling interval plus grace window (about 30-45s in my tests), which is fine for 1-5 minute async renders and much simpler to reason about than managing leases inside every render step.

## Network isolation

- `internal` (`internal: true`): holds `postgres`, `redis`, `seed`, `api`, `worker`, and `reconciler`. Postgres and Redis expose no host ports and cannot reach the outside network.
- `app_net`: connects `edge`, `api`, `probe`, `reconciler`, `prometheus`, and `grafana`.
- Only `edge` (`localhost:8080`) faces the user, serving the UI and proxying `/api/*` via relative paths in `frontend/config.js`.
