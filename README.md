# EDXSO AI Content Studio

Async video-ad generation studio and credit ledger built for **EDXSO — DevSecOps & Product Security Intern (Assignment 1)**. All seeded accounts (`@fictional.edxso.demo`) and 30–90s video renders are synthetic test data.

Every design choice centers on two failure modes from the brief: requests timing out before a 1–5 minute render finishes, and users losing credits or leaking data when something goes wrong.

---

## How it works

1. **Async jobs (`POST /api/generate` → `202 Accepted`):**
   FastAPI reserves 1 credit and records the job in PostgreSQL first, then enqueues the job ID onto Redis for Celery workers (`acks_late=True`, `worker_prefetch_multiplier=1`). Clients poll `GET /api/jobs/{id}`, which returns `404` if the job belongs to another user.
2. **Credit escrow & append-only ledger (adapted from `LedgerSwitch`):**
   Credit handling follows the same invariants as my [LedgerSwitch](https://github.com/devantaris) payment-switch project:
   - `pg_advisory_xact_lock` on `(user_id, Idempotency-Key)` stops concurrent duplicate submits from double-reserving.
   - `credit_ledger` is append-only (`BEFORE UPDATE OR DELETE OR TRUNCATE` triggers reject edits).
   - Partial unique indexes allow at most one `reserve` and one settlement (`capture` or `release`) per `job_id`.
3. **Crash recovery & reconciler (`backend/app/reconciler.py`):**
   A 15-second loop re-publishes jobs committed in Postgres if Redis dropped the initial push, recovers jobs left `running` after a worker `SIGKILL`, releases credits on expired jobs, and checks that `accounts.reserved` matches open ledger entries.
4. **Incident detection (`probe/` + Prometheus + Grafana):**
   A small Python probe fetches the live frontend `/config.js` and JS files every 20s to catch accidental `localhost` origins and tests `/api/auth/login` → `POST /api/generate` → `GET /api/jobs/{id}`. In testing, deploying a `http://localhost:8000/api` config triggered `FrontendGenerateJourneyBroken` in **70.3 seconds**.

---

## Quick start

### Windows (PowerShell)
```powershell
.\scripts\up.ps1       # generates local .env from .env.example if missing, builds & starts stack
.\scripts\smoke.ps1    # checks /config.js origin, /api/health, auth, and idempotent job replay
```

### Linux / macOS
```bash
cp .env.example .env   # replace all change-me-* placeholders
make up
make smoke
```

- **Studio UI:** `http://localhost:8080`
- **Prometheus & Alerts:** `http://127.0.0.1:9090/alerts`
- **Grafana Dashboard:** `http://127.0.0.1:3000` (read-only local Viewer enabled)

---

## Measured highlights (Part A & Part B)

- **Crash & retry tests (`scripts/verify_part_a.py`):** Verified idempotent replay (`202` + `Idempotent-Replayed: true`), `422` payload mismatch, `404` cross-user isolation, transient retries without double charging, terminal refund, and `SIGKILL` mid-job recovery (`133` reserves = `132` captures + `1` release across all test runs).
- **50-user `k6` load test (`docs/LOAD_TEST_REPORT.md`):** Scaling from `1 worker × 2 slots` to `4 workers × 4 slots` dropped total queue drain from **`768.66s` (`12m 49s`)** to **`125.09s` (`2m 05s`)** (`6.1×` faster) and oldest queued job wait from **`732.29s`** to **`86.0s`**, with `0%` HTTP failures.
- **Security hardening & retests (`scripts/verify_part_b.py`):** Migrated app/worker DB role from superuser (`53` users visible without `WHERE`) to least-privilege `edxso_app` with PostgreSQL `FORCE ROW LEVEL SECURITY` (`0` cross-tenant rows, ledger `DELETE` rejected), throttled a `45`-request burst with `28 × 429` + blocked `/.env`/SQLi/XSS/scanner probes (`403`), enforced `ALLOW_FAULT_INJECTION=false` (`403` for creators), and fired `RepeatedAuthFailures` + `EnumerationOrUnauthorizedProbeSpike` live in Prometheus.

---

## Docs

- **Part A (Architecture & Reliability)**
  - [System Architecture](docs/ARCHITECTURE.md) ([diagram PNG](docs/diagrams/system-architecture.png))
  - [Operations, Deploy, Rollback & Reconciliation Runbook](docs/RUNBOOK.md)
  - [Part A Verification Evidence](docs/PART_A_VERIFICATION.md)
  - [50-User k6 Load Test Report](docs/LOAD_TEST_REPORT.md)
- **Part B (AppSec, Postmortem & DevSecOps)**
  - [Blameless Incident Postmortem & Credit Reconciliation Plan](docs/POSTMORTEM.md)
  - [Application Security Review, Findings Register & AI Agent Answer](docs/SECURITY_REVIEW.md)
  - [Security Architecture & Trust Boundaries](docs/diagrams/security-trust-boundaries.png) · [Visual Security Assessment Matrix](docs/diagrams/security-assessment.png)
  - [Security & Operational Incident Response Runbook](docs/INCIDENT_RESPONSE_RUNBOOK.md)
  - [DevSecOps Security & Release Gate Workflow](.github/workflows/security.yml)
  - [Part B Before/After Evidence](docs/evidence/part_b_after.txt) · [Security Alerts Proof](docs/evidence/prometheus-security-alerts.png)

---

## AI tool disclosure

AI coding assistance (Gemini / Antigravity) was used to scaffold modules, draft documentation, and write test scripts. All database constraints, `SIGKILL` worker recovery, alert firing (`70.3s`), browser captures, `k6` before/after benchmarks, Part B RLS isolation, Nginx WAF/`429` tests, and live security alerts were executed and verified directly against the live Docker Compose stack.
