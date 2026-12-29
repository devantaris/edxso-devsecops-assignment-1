# EDXSO AI Content Studio — Operations, Deployment & Rollback Runbook

> **Scope:** Fictional assessment environment (`@fictional.edxso.demo`) demonstrating Part A reliability, reproducible infrastructure, monitoring/alerting, and credit safety.

---

## 1. Architecture & Credit Safety Summary

- **Entry & Edge (`edge`, port `8080`):** Nginx reverse proxy serving the static frontend bundle (`frontend/`) and forwarding `/api/*` to FastAPI (`api:8000`) while injecting `X-Request-Id` on every request.
- **API (`api`, port `8000`):** FastAPI service validating JWT sessions, requiring `Idempotency-Key` on `POST /api/generate`, reserving credits atomically in PostgreSQL, and enqueueing jobs to Redis.
- **Queue & Workers (`redis`, `worker`):** Celery (`acks_late=True`, `worker_prefetch_multiplier=1`, `task_reject_on_worker_lost=True`) simulating 30–90 second generation with bounded retries and backoff.
- **Credit Ledger (`db/init/001_schema.sql`, `backend/app/ledger.py`):** Adapted from the candidate's **LedgerSwitch** payment-switch project:
  - `accounts(available, reserved)` with `CHECK (available >= 0 AND reserved >= 0)`.
  - Append-only `credit_ledger` table protected by database `BEFORE UPDATE OR DELETE OR TRUNCATE` triggers.
  - Partial unique indexes (`credit_ledger_one_reserve_per_job`, `credit_ledger_one_settlement_per_job`) guaranteeing each job can reserve at most once and settle (`capture` or `release`) at most once.
- **Reconciler (`reconciler`, metrics on `:9101`):** Runs every 15 seconds to republish committed jobs whose broker push failed, detect orphaned jobs whose worker crashed (`status = 'running'` past `simulated_duration_sec + grace` with no active Celery task), expire hour-old queued jobs, and audit `accounts.reserved` against `credit_ledger`.
- **Synthetic Origin Probe (`probe`, metrics on `:9102`):** Continuously inspects the live served frontend bundle/config for accidental `localhost` / `127.0.0.1` URLs and tests `/api/auth/login` → `POST /api/generate` → `GET /api/jobs/{id}` using the origin configured in the live frontend.

---

## 2. Environment Configuration

Copy `.env.example` to `.env` before running Compose directly (or run `./scripts/up.ps1`, which generates random local secrets into `.env` if missing).

Required variables (enforced via `${VAR:?}` in `docker-compose.yml`):

| Variable | Purpose | Notes |
|---|---|---|
| `IMAGE_TAG` | Container tag for deploy/rollback | Defaults to `dev`; `deploy` sets short git SHA |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | PostgreSQL credentials | Isolated on Docker `internal` network |
| `REDIS_PASSWORD` | Redis broker password | Isolated on Docker `internal` network |
| `JWT_SECRET` | HS256 signing key | Generate ≥32 random bytes locally |
| `FRONTEND_API_BASE_URL` | Frontend API origin | Must stay `/api`; never `localhost` |
| `DEMO_USER_PASSWORD` | Password for seeded `@fictional.edxso.demo` users | Never commit real `.env` values |
| `SYNTHETIC_PROBE_PASSWORD` | Password for `probe-bot@fictional.edxso.demo` | Never commit real `.env` values |
| `GF_SECURITY_ADMIN_PASSWORD` | Local Grafana admin password | Never commit real `.env` values |

---

## 3. Setup & Startup

### Windows (PowerShell)
```powershell
.\scripts\up.ps1
.\scripts\smoke.ps1
```

### Linux / macOS
```bash
cp .env.example .env   # Replace all change-me-* placeholders
make up
make smoke
```

Local URLs once running:
- **Studio App (via Edge):** `http://localhost:8080`
- **Prometheus & Alerts:** `http://localhost:9090/alerts`
- **Grafana Dashboard:** `http://localhost:3000`

---

## 4. Deployment & Rollback Procedure

### Automated Tag-Based Deploy
- **Windows:** `.\scripts\deploy.ps1`
- **Linux/macOS:** `make deploy`

What deploy executes:
1. Saves the current `IMAGE_TAG` to `.last_deployed_tag`.
2. Tags new backend/probe images with the current short git SHA (`git rev-parse --short HEAD`).
3. Runs `docker compose up -d` (which executes idempotent `seed` checks before `api` starts).
4. Runs `smoke` (`smoke.ps1` / `smoke.sh`), checking `/config.js` for `localhost` leaks, `/api/health`, login, idempotent `POST /api/generate`, and `GET /api/jobs/{id}`.
5. **Automatic rollback:** If smoke verification fails, `rollback` immediately restores the previous `IMAGE_TAG` and re-verifies health.

### Manual Rollback
- **Windows:** `.\scripts\rollback.ps1` (or `.\scripts\rollback.ps1 -TargetTag <sha>`)
- **Linux/macOS:** `make rollback` (or `./scripts/rollback.sh <sha>`)

> **Migration compatibility rule:** Schema changes are additive and backward-compatible so rolling back application containers never requires a destructive database downgrade.

---

## 5. How Failed & Abandoned Jobs Are Reconciled

1. **Transient worker exception (`attempts < max_attempts`):** Worker sets job back to `queued` and calls `self.retry()` with exponential backoff. Credits stay `reserved` (not released, not double-reserved).
2. **Terminal worker failure (`attempts >= max_attempts`):** Worker atomically marks job `failed`, inserts a single `release` ledger row, and increments `accounts.available` while decrementing `accounts.reserved`.
3. **Worker killed mid-sleep (`SIGKILL` / OOM):**
   - Celery `acks_late=True` and `task_reject_on_worker_lost=True` preserve unacknowledged broker delivery.
   - Independently, `reconciler` polls every 15s for `status = 'running'` rows older than `simulated_duration_sec + JOB_STALE_GRACE_SEC` that do not appear in Celery `inspect().active()`.
   - If `attempts < max_attempts`, `reconciler` assigns a fresh `celery_task_id` and re-queues the job; if retries are exhausted, it atomically fails the job and releases the reserved credit.
4. **Ledger invariant safeguard:** `reconciler` checks `accounts.reserved == sum(open reserve - capture/release)` across all users. Any discrepancy triggers `CreditLedgerInvariantMismatch` instead of guessing an automatic balance adjustment.
