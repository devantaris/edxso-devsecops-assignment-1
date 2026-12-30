# Application Security Review & Fixes (Part B Story)

> **Scope note:** I tested **only** our local Docker stack (`http://localhost:8080`) using fake `@fictional.edxso.demo` accounts. Zero tests ran against live `edxso.com` or any third-party system.

Visual companions: [Trust Boundaries](diagrams/security-trust-boundaries.png) · [Visual Assessment Matrix](diagrams/security-assessment.png)

---

## 1. Mapping what sits in front of attackers (Attack Surface)

If someone opens our app or points an automated script at it, here is every piece involved:

- **Public web & Edge (`edge` Nginx on `:8080`):** Serves static HTML/CSS/JS + `/config.js` and proxies `/api/*`.
- **Unauthenticated endpoints:** `GET /api/health`, `POST /api/auth/register` (always assigns `role = 'creator'`), `POST /api/auth/login` (`pbkdf2_sha256`, 200k rounds), and `POST /api/telemetry/client-error`.
- **Creator endpoints (`Bearer JWT`):** `GET /api/me`, `POST /api/generate`, `GET /api/jobs`, `GET /api/jobs/{job_id}`.
- **Admin endpoint (`role = 'admin'` only):** `GET /api/admin/overview` (aggregate job counts & ledger mismatch check).
- **Private internal tier (`internal: true` network):** FastAPI (`:8000` + `/metrics`), Celery `worker`, `reconciler`, `postgres:16`, and `redis:7` expose **no host ports** to the outside.
- **Storage & AI API keys (local scope vs. real prod):** In this local demo, jobs simulate renders in Postgres with zero paid API keys. In production, real generated MP4s belong in a **private S3/R2 bucket** served via short-lived (`<= 5 min`) pre-signed URLs after checking `jobs.user_id`, with AI provider keys kept strictly inside worker env vars.

---

## 2. Checking the frontend bundle: what is public vs. true secrets

Anything Nginx sends to the browser (`/`, `/config.js`, `/app.js`, `/styles.css`) is readable by anyone with Chrome DevTools.

- **Safely public (`frontend/config.js`):** Only holds `apiBaseUrl: "/api"` and `environmentLabel: "Fictional Assessment Demo"`, served with `Cache-Control: no-store`. Route names like `/api/generate` are normal public API paths.
- **True secrets (must stay server-only):** `JWT_SECRET`, Postgres & app DB passwords, demo/probe passwords, `ALLOW_FAULT_INJECTION`, internal Postgres/Redis hostnames, and external AI billing keys.
- **Verified check:** Scanning live served `/`, `/config.js`, and `/app.js` confirmed **`leaked_secrets=0`** and **`has_localhost=False`**.

---

## 3. Finding problems, fixing them step by step, and re-testing

Before hardening anything, I ran a baseline check ([part_b_before.txt](evidence/part_b_before.txt)), applied three practical fixes, and re-ran everything ([part_b_after.txt](evidence/part_b_after.txt) via [verify_part_b.py](../scripts/verify_part_b.py)).

### Fix 1 (`F-01 · High`): The API ran as Postgres superuser with Row Level Security off
- **Before:** The backend connected as `edxso_admin` (`usesuper = t`) and `rowsecurity` was `f` on every table. Running a plain `SELECT count(DISTINCT user_id) FROM jobs` without a `WHERE` filter exposed all **`53` users' data** at once.
- **What we changed ([002_rls_least_privilege.sql](../db/init/002_rls_least_privilege.sql), [db.py](../backend/app/db.py)):**
  - Created a non-superuser role `edxso_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`) and revoked `UPDATE`/`DELETE`/`TRUNCATE` on `credit_ledger`.
  - Turned on `FORCE ROW LEVEL SECURITY` on `accounts`, `jobs`, and `credit_ledger`, checking `app.current_user_id` inside every user request (`get_user_conn`). Trusted background jobs (`reconciler`, `worker`, `login`) explicitly opt into `get_system_conn`.
- **After retest (`CLOSED`):**
  - `edxso_app` shows `rolsuper = f, rolbypassrls = f`.
  - Querying `jobs` without context returns **`0` rows**.
  - Setting Alice's UUID returns Alice's **`9` jobs (`distinct_users_visible_to_alice = 1`, `bobs_jobs_visible_to_alice = 0`)**.
  - Trying `DELETE FROM credit_ledger` fails with **`permission denied`**.

### Fix 2 (`F-02 · High`): Nginx Edge had no rate limit, no WAF blocks, and no CSP
- **Before (controlled scraping test before fix):** Firing `30` rapid hits at `/api/health` returned **`30 × 200 OK`**. Probing `GET /.env` returned `200` (because the SPA router served `index.html`), a `UNION SELECT` query returned `200`, and `Content-Security-Policy` was missing.
- **What we changed ([edge/nginx.conf](../edge/nginx.conf)):**
  - Added token-bucket rate limits returning `429`: `2 req/s` (`burst=5`) on `/api/auth/` and `10 req/s` (`burst=15`) on `/api/`.
  - Added `403` blocks for dotfiles (`/.env`, `/.git`), scanner tools (`sqlmap`, `nikto`, `nmap`, `scrapy`, etc.), and obvious SQLi/XSS URL payloads (`UNION SELECT`, `DROP TABLE`, `<script>`, `../`).
  - Added strict `Content-Security-Policy`, `X-Frame-Options: DENY`, `nosniff`, and `Permissions-Policy`.
- **After retest (`CLOSED`):**
  - Firing `45` rapid concurrent requests gave `17 × 200 OK` and **`28 × 429 Too Many Requests`**.
  - `/.env`, `/.git/config`, SQLi query, `<script>` probe, and `sqlmap` UA all returned **`403 Forbidden`**. CSP and `X-Frame-Options` headers appeared on `/`.
- **Honest Edge limitations (what Cloudflare/Nginx cannot stop alone):**
  - Stops high-rate single-IP scraping and known scanner user agents, **but cannot stop** a scraper rotating residential proxies slowly (`< 2 req/s`), nor a bot using a valid stolen creator account. Those need Cloudflare Turnstile / Bot Management + server-side AuthZ, RLS, and credit limits.

### Fix 3 (`F-03 & F-04 · Medium / Pass`): Blocking fault-injection abuse + verifying RBAC & IDOR
- **Before:** Any normal logged-in creator could pass `simulate_fail_times: 1..5` to `POST /api/generate` and deliberately clog worker retry slots.
- **What we changed:** Added `ALLOW_FAULT_INJECTION=false` ([.env.example](../.env.example)) and blocked `simulate_fail_times > 0` for non-admin users in [main.py](../backend/app/main.py).
- **After retest (`CLOSED & PASS`):**
  - Creator Alice sending `simulate_fail_times=2` -> **`403 Forbidden`**.
  - Creator Alice requesting `GET /api/admin/overview` -> **`403 Forbidden`**.
  - Creator Bob fetching Alice's job `GET /api/jobs/{alice_job_id}` -> **`404 Not Found`** (so IDs can't be enumerated).

### Accepted Local Scope Note (`F-05 · Info`)
This demo runs over local HTTP (`:8080`) without paid cloud storage. Real production adds HTTPS/TLS via Cloudflare + Turnstile and stores generated MP4s in private R2/S3 storage with short pre-signed URLs.

---

## 4. CI/CD Security Gates & Live Alerts ([security.yml](../.github/workflows/security.yml))

Every push and PR to `main` runs three security jobs automatically:

| Check | Policy | Why |
|---|---|---|
| **Gitleaks secret scan**, **`.env` tracked check**, **`localhost` grep in `frontend/`** | **BLOCKS RELEASE** (`exit 1`) | Stops leaked credentials and replays of the Friday `localhost:8000` incident |
| **Python syntax, Compose config & `pip-audit`** | **BLOCKS RELEASE** (`exit 1`) | Catches broken configs and fixable Python library CVEs before deploy |
| **Trivy scan (`CRITICAL` OS/lib CVEs)** on `backend` & `probe` images | **BLOCKS RELEASE** (`exit 1`) | Keeps known critical container vulnerabilities out of production |
| **Trivy scan (`HIGH` & `MEDIUM` CVEs)** | **WARNS ONLY** (`exit 0`) | Flags non-critical distro CVEs for triage without freezing urgent hotfixes |

Live runtime alerts in [alerts.yml](../observability/alerts.yml) watch for attacks in progress. Sending `28` bad-token `401` hits and `28` `404` job probes fired both **`RepeatedAuthFailures`** and **`EnumerationOrUnauthorizedProbeSpike`** live in Prometheus ([prometheus-security-alerts.png](evidence/prometheus-security-alerts.png)), backed by our 6-step [INCIDENT_RESPONSE_RUNBOOK.md](INCIDENT_RESPONSE_RUNBOOK.md).

---

## 5. Assignment Question: How Do We Handle AI Browser Agents & Unauthorized Users?

> *"If an AI browser agent or an unauthorized user interacts with a web application, how would you determine what they can see, what they can access, what they can extract and what controls would reduce that risk?"*

Think of an AI browser agent like a super-fast user who has **Chrome DevTools open at all times**:

1. **How to check what they can SEE:**
   Remember that every byte sent to the browser - HTML, CSS, `/config.js`, JS bundles, DOM text, error messages, and API responses - is visible. We check this by opening Network DevTools/HAR logs as an unauthenticated visitor, grepping bundles for internal hostnames or secrets (`Gitleaks`), and testing `/.env` or `/.git`.
2. **How to check what they can ACCESS:**
   Unlike a dumb `curl` loop, an AI browser agent clicks UI elements, fills forms, and replays authenticated fetches from JS. We test every API route across 4 states - anonymous, Creator A (`Alice`), Creator B (`Bob`), and `Admin` - and tamper payload fields (`simulate_fail_times`, foreign `job_id`s), plus query Postgres directly without `WHERE`.
3. **How to check what they can EXTRACT:**
   Separate safe public info (`/api` path, public landing copy) from damage: other creators' prompts/videos (`IDOR`), admin counts (`RBAC`), dotfile configs, bulk scraping of demo content, or silently burning paid GPU/credit quota.
4. **Controls that actually cut the risk:**
   - **Browser = untrusted:** Keep secrets, prompts, and billing rules off the client; ship only relative `/api`.
   - **Server AuthZ + DB RLS:** Derive `user_id` strictly from verified JWTs, return `404` on foreign IDs, block test flags (`403`), and keep `FORCE ROW LEVEL SECURITY` on tenant tables so a missed `WHERE` still returns `0` rows.
   - **Stop automated clicks & scraping:** Rate limit (`429`), block scanner UAs (`403`), require Cloudflare Turnstile on signup/login/generate in prod, cap usage with `accounts.available >= 1` + `Idempotency-Key`, and serve media only via private signed URLs (`<= 5 min`).
   - **Alert fast:** Trigger `RepeatedAuthFailures` and `EnumerationOrUnauthorizedProbeSpike` when automated probing starts.

---

## 6. AI Tool Disclosure

AI coding assistance (Gemini / Antigravity) helped draft the Nginx rules, Postgres RLS policies, GitHub Actions workflow, verification scripts, and docs. Every Before/After SQL role check, RLS isolation test, Nginx `429`/`403` burst, fault-injection `403`, bundle check, and live Prometheus alert was executed directly against the local Docker Compose stack and verified from captured outputs.
