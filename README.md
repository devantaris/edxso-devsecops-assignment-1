# EDXSO AI Content Studio

An async AI video-ad studio and credit system built for **EDXSO - DevSecOps & Product Security Intern (Assignment 1)**. All seeded accounts (`@fictional.edxso.demo`) and 30–90s video renders are synthetic test data.

---

## Why I built it this way

The brief starts with two real problems:
1. A video render takes **1–5 minutes**, so if the web request waits for it, HTTP connections time out and users lose paid credits.
2. In the fictional Friday incident, someone shipped `http://localhost:8000/api` in the frontend. `5xx` API metrics stayed at `0%` because requests never even left the user's laptop - yet **312 generations failed** and customers had to message WhatsApp before anyone noticed.

So every piece of this repo focuses on two simple questions:
- **How do we make sure no user ever gets double-charged or loses credits on a crash?**
- **How do we catch broken deploys, bad configs, scrapers, and data leaks before users do?**

---

## How it works (step by step)

1. **You click Generate (`POST /api/generate` → `202 Accepted`):**
   FastAPI locks `(user_id, Idempotency-Key)`, moves `1` credit from `available` to `reserved`, creates a `queued` job row, writes a `'reserve'` entry to `credit_ledger`, pushes the job ID to Redis, and returns right away.
2. **A background worker picks it up:**
   Celery workers (`acks_late=True`, `worker_prefetch_multiplier=1`) render the job cleanly. On success, the credit moves to `'capture'`. On permanent failure after 3 retries, it moves back to `available` with a `'release'` row.
3. **Database rules protect the money (`LedgerSwitch` pattern):**
   Reusing the append-only ledger rules from my [LedgerSwitch](https://github.com/devantaris) project, database triggers block edits/deletes on `credit_ledger`, and partial unique indexes make it impossible to capture or release the same job twice.
4. **If a worker dies mid-job, a reconciler cleans up:**
   Every 15s, `reconciler.py` finds committed jobs Redis missed, catches `running` jobs abandoned after a `SIGKILL`, and checks that `accounts.reserved` always matches open ledger entries.
5. **If `localhost` ever sneaks into the frontend again, two guards stop it:**
   GitHub Actions blocks `localhost` URLs in `frontend/` before merge, and a live `probe` container checks `/config.js` + runs a test Generate flow every 20s (catching a `localhost:8000` break in **70.3s**).
6. **Least-privilege DB, Edge WAF, and CI security checks harden the stack:**
   App/worker DB queries run as non-superuser `edxso_app` with PostgreSQL Row Level Security (`FORCE RLS`), Nginx throttles bursts (`429`) and blocks scanners/`/.env`/SQLi (`403`), and CI runs `Gitleaks`, `pip-audit`, and `Trivy`.

---

## Quick start

**Windows (PowerShell):**
```powershell
.\scripts\up.ps1      # creates local .env from .env.example if missing and starts Docker Compose
.\scripts\smoke.ps1   # checks /config.js, /api/health, login, and idempotent job replay
```

**Linux / macOS:**
```bash
cp .env.example .env  # replace all change-me-* placeholders first
make up
make smoke
```

- **Studio UI:** `http://localhost:8080`
- **Prometheus & Alerts:** `http://127.0.0.1:9090/alerts`
- **Grafana Dashboard:** `http://127.0.0.1:3000`

---

## Read the docs (short, plain-English guides)

**Part A - Reliability, Monitoring & Load Testing**
- [How the Architecture Fits Together](docs/ARCHITECTURE.md) ([diagram](docs/diagrams/system-architecture.png))
- [Part A Tests & Live Crash Proof](docs/PART_A_VERIFICATION.md)
- [50-User k6 Load Test Story](docs/LOAD_TEST_REPORT.md)
- [Setup, Deploy & Rollback Runbook](docs/RUNBOOK.md)

**Part B - Postmortem, Security & DevSecOps**
- [Friday Outage Postmortem & Refund Plan](docs/POSTMORTEM.md)
- [Security Review, Fixes & AI Agent Answer](docs/SECURITY_REVIEW.md)
- [Security Diagrams: Trust Boundaries](docs/diagrams/security-trust-boundaries.png) · [Visual Assessment](docs/diagrams/security-assessment.png)
- [Incident Response Runbook](docs/INCIDENT_RESPONSE_RUNBOOK.md)
- [GitHub Actions Security Gate](.github/workflows/security.yml)

---

## AI disclosure

AI coding assistance (Gemini / Antigravity) helped scaffold starter modules, clean up docs, and write verification scripts. I chose the credit-ledger design from my `LedgerSwitch` project, picked the crash recovery and monitoring approach, and ran every Docker test, `SIGKILL` crash proof, `k6` load run, RLS isolation test, Nginx burst check, and Prometheus alert trigger myself against the live stack.
