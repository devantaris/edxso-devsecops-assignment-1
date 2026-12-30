# Setup, Deployment, Rollback & Reconciliation Runbook

Fictional demo environment (`@fictional.edxso.demo`) for running, deploying, rolling back, and troubleshooting the EDXSO AI Content Studio locally.

---

## 1. Environment variables (`.env`)

Copy `.env.example` to `.env` before running Docker Compose directly (or run `.\scripts\up.ps1`, which fills `.env` with fresh random local values if missing). Every required variable uses `${VAR:?}` in `docker-compose.yml` so nothing boots with empty credentials:

- Postgres & Redis (`internal` network): `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `APP_DB_USER`, `APP_DB_PASSWORD`, `REDIS_PASSWORD`
- App & Edge: `IMAGE_TAG` (defaults to `dev`, set to short git SHA on deploy), `JWT_SECRET`, `FRONTEND_API_BASE_URL` (must stay `/api`), `ALLOW_FAULT_INJECTION` (`false` in prod mode)
- Seed & Grafana: `DEMO_USER_PASSWORD`, `SYNTHETIC_PROBE_PASSWORD`, `GF_SECURITY_ADMIN_PASSWORD`

---

## 2. Starting the stack

Windows (PowerShell):
```powershell
.\scripts\up.ps1
.\scripts\smoke.ps1
```

Linux / macOS:
```bash
cp .env.example .env   # replace all change-me-* placeholders first
make up
make smoke
```

Local URLs:
- Studio UI (Nginx edge): `http://localhost:8080`
- Prometheus & Alerts: `http://127.0.0.1:9090/alerts`
- Grafana Dashboard: `http://127.0.0.1:3000`

---

## 3. Deploying and rolling back

- Deploy: `.\scripts\deploy.ps1` (Windows) or `make deploy` (Linux/macOS)
- Manual rollback: `.\scripts\rollback.ps1` (Windows) or `make rollback` (Linux/macOS)

What `deploy` does step by step:
1. Saves the currently running `IMAGE_TAG` into `.last_deployed_tag`.
2. Builds `edxso-studio-backend` and `edxso-studio-probe` tagged with `git rev-parse --short HEAD`.
3. Runs `docker compose up -d` (`seed` runs idempotent DB role, RLS, and demo-user checks before `api` starts).
4. Runs `smoke` to check `/config.js` for `localhost`, `/api/health`, login, idempotent `POST /api/generate`, and `GET /api/jobs/{id}`.
5. If `smoke` fails, deploy calls `rollback` automatically and restores the previous tag. Schema migrations are kept additive (`001_schema.sql`, `002_rls_least_privilege.sql`) so container rollbacks never need a database downgrade.

---

## 4. How failed and stuck jobs reconcile

1. Temporary worker failure (`attempts < 3`): `tasks.py` resets `jobs.status = 'queued'` and calls `self.retry()` with backoff. Credits remain held in `reserved`.
2. Exhausted retries (`attempts >= 3`): `tasks.py` atomically sets `status = 'failed'`, writes one `'release'` ledger row, and returns `1` credit to `accounts.available`.
3. Worker killed mid-job (`SIGKILL` / OOM): Every 15 seconds, `reconciler.py` checks `running` rows older than `simulated_duration_sec + grace` that do not appear in Celery `inspect().active()`. If retries remain, it pushes a fresh Celery task; otherwise it fails the job and releases the credit.
4. Ledger mismatch protection: `reconciler.py` compares `accounts.reserved` against open ledger entries and fires `CreditLedgerInvariantMismatch` instead of guessing an automatic balance adjustment.
