# EDXSO AI Content Studio

Async AI video-ad studio and credit ledger built for **EDXSO - DevSecOps & Product Security Intern (Assignment 1)**. All seeded users (`@fictional.edxso.demo`) and 30-90s renders are synthetic test data.

---

## Quick Start (1 Command to Run & Test)

Requirements: Docker + Docker Compose (no Node/npm install needed - the frontend is plain static HTML/CSS/JS served by Nginx).

**Linux / macOS / Git Bash (or WSL):**
```bash
git clone https://github.com/devantaris/edxso-devsecops-assignment-1.git
cd edxso-devsecops-assignment-1
make up        # auto-generates .env, builds containers, runs smoke test, prints login details
```

**Windows (Command Prompt or PowerShell):**
```bat
git clone https://github.com/devantaris/edxso-devsecops-assignment-1.git
cd "edxso-devsecops-assignment-1"
scripts\up.cmd    :: auto-generates .env, starts Docker Compose, runs smoke test, prints login details
```

Once it finishes:
- **Open Studio UI:** `http://localhost:8080` -> click **Create account** for 10 free credits immediately, or click **Fill Alice** and use the `DEMO_USER_PASSWORD` printed in your terminal (also in `.env`).
- **Grafana Dashboard:** `http://127.0.0.1:3000`
- **Prometheus Alerts:** `http://127.0.0.1:9090/alerts`
- **Run full test suites:**
  - `python scripts/verify_part_a.py` (tests idempotency replay, `404` isolation, retries, refunds, and killing the worker mid-job with `SIGKILL`)
  - `python scripts/verify_part_b.py` (tests Postgres RLS isolation, Nginx `429` burst throttling, WAF `403` blocks, fault-injection `403`, and firing Prometheus alerts)
- **Stop containers:** `docker compose down` (or `make down`)

---

## Why I built it this way

The brief gives two main problems to solve:

1. A video render takes 1-5 minutes. If the API holds the HTTP request open, connections time out and users still lose credits.
2. In the fictional Friday outage, someone deployed `http://localhost:8000/api` in the frontend. Server `5xx` stayed at `0%` because browsers never reached the backend, yet 312 generations failed and credits vanished before anyone noticed.

Every piece here solves one of those risks: never double-charge or drop credits when workers crash, and catch bad deploys, scrapers, or data leaks automatically.

---

## How it works step by step

1. **Creator clicks Generate (`POST /api/generate` -> `202 Accepted`):** FastAPI locks `(user_id, Idempotency-Key)`, moves `1` credit from `available` to `reserved`, creates a `queued` job row, writes `'reserve'` to `credit_ledger`, pushes the job ID to Redis, and returns right away.
2. **Worker processes it (`acks_late=True`, `worker_prefetch_multiplier=1`):** On success, one transaction marks the job `succeeded` and appends `'capture'`. After 3 failed attempts, it marks it `failed` and appends `'release'` back to `available`.
3. **Database rules protect the ledger (`LedgerSwitch` pattern):** I reused the append-only ledger invariants from my [LedgerSwitch](https://github.com/devantaris) payment-switch project. Postgres triggers block `UPDATE`, `DELETE`, and `TRUNCATE` on `credit_ledger`, and partial unique indexes enforce at most one `'reserve'` and one settlement (`'capture'` or `'release'`) per `job_id`.
4. **Reconciler catches crashed workers (`backend/app/reconciler.py`):** Every 15s it finds committed jobs Redis missed, catches `running` jobs orphaned after a `SIGKILL` using active worker inspection + stale thresholds, and alerts if `accounts.reserved` ever disagrees with open ledger rows.
5. **Origin probe catches `localhost` leaks (`probe/probe.py`):** Every 20s a container reads the live frontend `/config.js` + JS files for `localhost` / `127.0.0.1` and tests login -> generate -> poll. Simulating `localhost:8000` fired `FrontendGenerateJourneyBroken` in `70.3s`.
6. **Part B hardening & CI gates:** App and worker connections run as non-superuser `edxso_app` with Postgres `FORCE ROW LEVEL SECURITY`, Nginx enforces rate limits (`429`) and blocks dotfiles/SQLi/XSS/scanners (`403`), and GitHub Actions runs Gitleaks, `pip-audit`, origin checks, and Trivy scans.

---

## Docs & Evidence

**Part A - Reliability, Monitoring & Load Testing**
- [Architecture & Design Decisions](docs/ARCHITECTURE.md) ([diagram](docs/diagrams/system-architecture.png))
- [Part A Tests & SIGKILL Crash Proof](docs/PART_A_VERIFICATION.md)
- [50-User k6 Load Test Report](docs/LOAD_TEST_REPORT.md)
- [Setup, Deploy & Recovery Runbook](docs/RUNBOOK.md)

**Part B - Postmortem, Security & DevSecOps**
- [Friday Incident Postmortem & Refund Plan](docs/POSTMORTEM.md)
- [Security Review, Findings Register & AI Agent Answer](docs/SECURITY_REVIEW.md)
- [Trust Boundaries Diagram](docs/diagrams/security-trust-boundaries.png) / [Visual Security Assessment](docs/diagrams/security-assessment.png)
- [Incident Response Runbook](docs/INCIDENT_RESPONSE_RUNBOOK.md)
- [GitHub Actions Security Workflow](.github/workflows/security.yml)

---

## AI Disclosure

All architecture choices, credit ledger invariants (adapted from my `LedgerSwitch` project), crash recovery design, load-test plan, GitHub Actions gate policies, Nginx/RLS/alert rule policies, and all testing and debugging were my own work. I used **Gemini / Antigravity** (plus the **impeccable** skill for frontend styling) only as an assistant to clean up documentation, arrange code, draft verification script boilerplate, and finalize CI YAML syntax. Every metric, `SIGKILL` recovery trace, `k6` load run, SQL/RLS isolation output, Nginx `429`/`403` probe, Prometheus alert, and green CI run was executed and verified by me against the live stack and public repository.
