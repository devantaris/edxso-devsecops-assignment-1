# Setup, Deployment & Recovery Runbook

A practical guide to starting the local studio, shipping updates safely with automatic rollback, and understanding how failed jobs recover.

---

## 1. Environment config (`.env`)

Copy `.env.example` to `.env` before running Docker Compose directly (or run `.\scripts\up.ps1`, which creates `.env` with fresh local secrets automatically). Every required variable uses `${VAR:?}` in `docker-compose.yml` so nothing boots silently with blank secrets:

- **Database & Redis (private `internal` net):** `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `APP_DB_USER`, `APP_DB_PASSWORD`, `REDIS_PASSWORD`
- **App & Frontend:** `IMAGE_TAG` (short git SHA on deploy), `JWT_SECRET`, `FRONTEND_API_BASE_URL` (must stay `/api`), `ALLOW_FAULT_INJECTION` (`false` in prod mode)
- **Seed & Monitoring:** `DEMO_USER_PASSWORD`, `SYNTHETIC_PROBE_PASSWORD`, `GF_SECURITY_ADMIN_PASSWORD`

---

## 2. Starting up

**Windows (PowerShell):**
```powershell
.\scripts\up.ps1
.\scripts\smoke.ps1
```

**Linux / macOS:**
```bash
cp .env.example .env   # replace change-me-* placeholders
make up
make smoke
```

- **Studio UI:** `http://localhost:8080`
- **Prometheus & Alerts:** `http://127.0.0.1:9090/alerts`
- **Grafana Dashboard:** `http://127.0.0.1:3000`

---

## 3. Deploying and rolling back

- **Deploy:** `.\scripts\deploy.ps1` (Windows) or `make deploy` (Linux/macOS)
- **Manual rollback:** `.\scripts\rollback.ps1` (Windows) or `make rollback` (Linux/macOS)

What happens step by step during a deploy:
1. Saves the working `IMAGE_TAG` into `.last_deployed_tag`.
2. Builds images tagged with the current short Git commit (`git rev-parse --short HEAD`).
3. Runs `seed` migrations/setup first, then starts updated containers.
4. Runs `smoke` (`/config.js` check for `localhost`, `/api/health`, test login, idempotent job submit).
5. **Auto-rollback:** If smoke fails, deploy immediately restores the previous `IMAGE_TAG`. Schema changes are kept additive so rolling back app containers never needs a database downgrade.

---

## 4. How broken or crashed jobs recover

- **Temporary worker error (attempts `< 3`):** Worker resets the job to `queued` and retries with backoff. Credits stay safely in `reserved`.
- **Failed 3 times:** Worker marks the job `failed` and appends a `'release'` row so the user gets their credit back automatically.
- **Worker killed mid-job (`SIGKILL` / OOM):** Every 15 seconds, `reconciler.py` finds `running` jobs stuck past `simulated_duration_sec + grace` with no active worker holding them and re-queues them (or refunds after 3 tries).
- **Ledger invariant safeguard:** Reconciler continuously checks that `accounts.reserved` matches open `credit_ledger` rows and alerts on mismatch without mutating balances.
