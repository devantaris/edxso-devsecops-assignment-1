# Application Security Review & DevSecOps Assessment (Part B)

> **Scope & ethics notice:** All testing was performed exclusively against our local Docker Compose instance of `EDXSO AI Content Studio` (`http://localhost:8080`) using synthetic accounts (`@fictional.edxso.demo`). No production EDXSO systems or third-party websites were probed.

---

## 1. Attack-Surface Map

| Surface / Layer | Component & Location | Exposure | Auth / Trust Model | Primary Assets & Risks |
|---|---|---|---|---|
| **Edge Proxy & Static Web** | `edge` (`edge/nginx.conf`, `:8080`) | Host-exposed HTTP | Untrusted public traffic | SPA HTML/JS/CSS, `/config.js`, API proxy; scraping, dotfile probing, SQLi/XSS, missing headers |
| **Public API Endpoints** | `POST /api/auth/register`, `POST /api/auth/login`, `GET /api/health`, `POST /api/telemetry/client-error` | Via `edge` `/api/` | Unauthenticated (strict rate limit on `/api/auth/`) | Brute-force login, credential stuffing, mass account signup, telemetry spam |
| **Creator API Endpoints** | `GET /api/me`, `POST /api/generate`, `GET /api/jobs`, `GET /api/jobs/{job_id}` | Via `edge` `/api/` | HS256 Bearer JWT (`role IN ('creator','admin')`) | Cross-tenant IDOR on `{job_id}`, credit balance race, queue exhaustion (`simulate_fail_times`) |
| **Admin API Endpoint** | `GET /api/admin/overview` | Via `edge` `/api/` | Bearer JWT (`role = 'admin'`) | Platform-wide job counts & ledger mismatch inspection; vertical privilege escalation |
| **Metrics & Dashboards** | `api:8000/metrics`, `prometheus` (`:9090`), `grafana` (`:3000`) | `:9090` / `:3000` local; `/metrics` internal only | Internal monitoring / local Viewer | Operational metadata disclosure (kept off `:8080` public edge) |
| **Worker & Reconciler** | `worker` (`tasks.py`), `reconciler` (`reconciler.py`) | Internal Docker net only | Trusted backend identity (`app.bypass_rls = on`) | Stuck jobs, double ledger capture, orphaned Redis messages |
| **Data Stores** | `postgres:16`, `redis:7` | `internal: true` network only | `edxso_app` least-privilege DB role + PostgreSQL RLS | Multi-tenant `accounts`, `jobs`, append-only `credit_ledger`, passwords (`pbkdf2_sha256`), Redis queue |
| **Media & 3rd-Party APIs** | Simulated renderer (`sleep`) in local demo | None external | Local synthetic metadata only | *Production note:* real video files need private object storage (S3/R2) + short-lived signed URLs; external AI API keys must stay strictly on workers |

---

## 2. Frontend Bundle & Network Traffic Audit

Audited every file served to the browser by Nginx (`/`, `/config.js`, `/app.js`, `/styles.css`) via HTTP inspection and automated checks in [probe.py](../../probe/probe.py) and [verify_part_b.py](../../scripts/verify_part_b.py).

| Category | What Is Present in Browser Traffic / Bundle | Classification | Verdict |
|---|---|---|---|
| **Runtime config (`frontend/config.js`)** | `apiBaseUrl: "/api"`, `environmentLabel: "Fictional Assessment Demo"`, served with `Cache-Control: no-store` | **Public configuration** (safe) | Expected to be readable by any user or agent |
| **UI & API client (`frontend/app.js`)** | Relative fetch calls (`/api/auth/login`, `/api/generate`, `/api/jobs`), HTML rendering, telemetry beacon on network failure | **Public client logic** (safe) | No `localhost`/`127.0.0.1` URLs, no internal service names (`postgres`, `redis`), no source maps |
| **Secrets & backend config** | `JWT_SECRET`, `POSTGRES_PASSWORD`, `APP_DB_PASSWORD`, `DEMO_USER_PASSWORD`, `ALLOW_FAULT_INJECTION`, DB/Redis DSNs | **True secrets** | **`leaked_secrets=0`** verified in served bundle; kept exclusively in backend `.env` / server env |

### Key Rule
Anything shipped to the browser—HTML, JS, CSS, `/config.js`, network URLs, or DOM text—is **public by definition**. Authentication, authorization, billing/credit deductions, fault-injection gates, and proprietary rendering prompts remain strictly server-side.

---

## 3. Edge Controls (Cloudflare Equivalent), Scraping Test & Honest Limitations

Because this assessment runs locally without a paid domain/Cloudflare plan, equivalent Layer-7 controls are implemented in [edge/nginx.conf](../../edge/nginx.conf) and retested end-to-end against `http://localhost:8080`.

### Controls Implemented
1. **Tiered Token-Bucket Rate Limiting (`HTTP 429`):**
   - `/api/auth/` routes: `2 req/s` (`burst=5 nodelay`) to curb credential stuffing and mass signup.
   - `/api/` routes: `10 req/s` (`burst=15 nodelay`) to stop rapid API enumeration and bulk scraping.
2. **Edge WAF & Sensitive-Path Blocking (`HTTP 403`):**
   - Blocks dotfiles/repo metadata (`/.env`, `/.git`, `/.hg`, `/.svn`, `/.htaccess`, `/.DS_Store`) before SPA fallback can serve `index.html`.
   - Rejects scanner user agents (`sqlmap`, `nikto`, `nmap`, `masscan`, `gobuster`, `dirbuster`, `scrapy`, `wfuzz`) and inline SQLi/XSS/traversal patterns (`UNION SELECT`, `DROP TABLE`, `<script>`, `../`).
3. **Browser Security Headers:** Enforces strict `Content-Security-Policy` (`default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; object-src 'none'`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Permissions-Policy`.

### Controlled Scraping Test (Before vs. After)
Measured against our own demo stack (`docs/evidence/part_b_before.txt` vs `docs/evidence/part_b_after.txt`):
- **Before hardening:**
  - `30` rapid hits to `/api/health`: **`30 × 200 OK`** (`0` throttled)
  - `GET /.env`: **`200 OK`** (SPA fallback masked dotfile probing)
  - `?id=1%20UNION%20SELECT%201`: **`200 OK`**
  - `Content-Security-Policy`: **`MISSING`**
- **After hardening:**
  - `45` rapid concurrent hits: **`17 × 200 OK`, `28 × 429 Too Many Requests`**
  - `GET /.env`, `GET /.git/config`, SQLi query, XSS `<script>` probe, `sqlmap/1.7` UA: **all `403 Forbidden`**
  - `Content-Security-Policy` & `X-Frame-Options: DENY`: **present on every response**
  - Sustained `401`/`404` probing fired **Prometheus `EnumerationOrUnauthorizedProbeSpike` and `RepeatedAuthFailures`** ([prometheus-security-alerts.png](evidence/prometheus-security-alerts.png)).

### What Edge WAF / Rate Limits Can vs. Cannot Stop

| Can Stop | Cannot Stop Alone (Requires App/DB Defense) |
|---|---|
| Single-IP high-rate scraping & brute force (`429`) | **Low-and-slow scraping** distributed across rotating residential proxies (`< 2 req/s` per IP) |
| Automated vulnerability scanners & dotfile leaks (`403`) | **Authenticated abuse / IDOR** using a legitimate account token (`requires backend AuthZ + RLS`) |
| Drive-by inline XSS injection & clickjacking (`CSP`, `X-Frame-Options`) | **Browser-level AI agents** mimicking human clicks & TLS fingerprints (`requires Turnstile + server quotas + per-user rate/credit caps`) |

---

## 4. Findings Register & Verified Retests

Evidence logs: [part_b_before.txt](evidence/part_b_before.txt) · [part_b_after.txt](evidence/part_b_after.txt) · [prometheus-security-alerts.png](evidence/prometheus-security-alerts.png)

| ID | Severity | Asset | Finding & Evidence (Before) | Remediation Applied | Owner | Retest Result (After) |
|---|---|---|---|---|---|---|
| **F-01** | **High** | PostgreSQL (`accounts`, `jobs`, `credit_ledger`) | API connected as DB superuser `edxso_admin` (`usesuper=t`) with `rowsecurity=f` on all 4 tables. Querying `jobs` without `WHERE` exposed all **`53` users' rows**. | Added `db/init/002_rls_least_privilege.sql` (`FORCE ROW LEVEL SECURITY` on `accounts`, `jobs`, `credit_ledger`), least-privilege role `edxso_app` (`NOSUPERUSER NOBYPASSRLS`), `REVOKE UPDATE/DELETE/TRUNCATE` on `credit_ledger`, and split `get_user_conn` vs `get_system_conn` in `backend/app/db.py`. | Backend / DB | **CLOSED.** `edxso_app` (`rolsuper=f, rolbypassrls=f`), `0` jobs visible without `app.current_user_id`; under Alice's context: `9` Alice jobs (`1` distinct user, `0` of Bob's); `DELETE credit_ledger` -> `permission denied`. |
| **F-02** | **High** | Edge (`edge/nginx.conf`) | No rate limits (`30/30` rapid hits returned `200`), `GET /.env` returned `200`, SQLi query returned `200`, `Content-Security-Policy` absent. | Added `limit_req_zone` (`auth_limit` `2r/s`, `api_limit` `10r/s`, `429`), dotfile/scanner/SQLi/XSS `403` rules, and strict security headers (`CSP`, `X-Frame-Options`, `nosniff`, `Permissions-Policy`). | Infra / Edge | **CLOSED.** `45`-request burst throttled **`28 × 429`**; `/.env`, `/.git/config`, SQLi, XSS, `sqlmap` all **`403`**; CSP present. |
| **F-03** | **Medium** | API (`POST /api/generate`) | `simulate_fail_times` test flag was accepted from any authenticated creator, allowing artificial queue/retry exhaustion in non-test environments. | Added `ALLOW_FAULT_INJECTION=false` default (`.env.example`, `docker-compose.yml`) and gated `simulate_fail_times > 0` in `backend/app/main.py` to require `ALLOW_FAULT_INJECTION=true` or `admin` role. | Backend | **CLOSED.** Creator Alice submitting `simulate_fail_times=2` returns **`403 Forbidden`**. |
| **F-04** | **Low (Verified)** | API AuthZ (`GET /api/jobs/{id}`, `GET /api/admin/overview`) | Horizontal IDOR and vertical privilege escalation paths tested against creator accounts Alice & Bob. | Server derives `user_id` strictly from verified JWT `sub`, enforces `require_admin`, and returns `404` for other users' job IDs. | Backend | **PASS.** Creator Alice -> `/api/admin/overview` returns **`403`**; Bob -> Alice's job ID returns **`404`**. |
| **F-05** | **Info (Limitation)** | Media Storage & TLS | Demo returns simulated render metadata rather than real files on cloud storage, and runs HTTP locally (`:8080`). | Documented production design: store rendered videos in a **private S3/R2 bucket** served via short-lived pre-signed URLs (`<= 5 min`) after checking `jobs.user_id`, behind Cloudflare HTTPS + Turnstile. | Architecture | **DOCUMENTED** as out-of-scope local limitation (no paid cloud tier used). |

---

## 5. CI/CD Security Automation & Release Gates

Automated checks live in [`.github/workflows/security.yml`](../../.github/workflows/security.yml) and run on every push and pull request to `main`.

| Check / Tool | Triggered Job | What It Inspects | Policy Decision |
|---|---|---|---|
| **Gitleaks** (`gitleaks/gitleaks-action@v2`) | `secrets-and-origin-gate` | Full Git history (`fetch-depth: 0`) for leaked API keys, tokens, passwords | **BLOCKS RELEASE** (`exit 1` on any match) |
| **Bundle Origin Guard** (`grep` on `frontend/`) | `secrets-and-origin-gate` | Ensures frontend HTML/JS/`config.js` contains zero `localhost` / `127.0.0.1` URLs | **BLOCKS RELEASE** (`exit 1` — stops Friday incident replay) |
| **`.env` Tracking Check** (`git ls-files`) | `secrets-and-origin-gate` | Ensures live `.env` is never committed to Git | **BLOCKS RELEASE** (`exit 1`) |
| **Syntax & Compose Validation** | `dependency-and-syntax` | `py_compile` on backend/probe/scripts + `docker compose --env-file .env.example config` | **BLOCKS RELEASE** (`exit 1`) |
| **`pip-audit`** | `dependency-and-syntax` | Pinned Python dependencies (`backend/requirements.txt`, `probe/requirements.txt`) | **BLOCKS RELEASE** on fixable CVEs |
| **Trivy Container Scan** (`CRITICAL`) | `container-image-scan` | Built `backend` & `probe` images (`--ignore-unfixed`, OS + Python libs) | **BLOCKS RELEASE** (`exit-code: "1"`) |
| **Trivy Container Scan** (`HIGH,MEDIUM`) | `container-image-scan` | Built `backend` image non-critical CVEs | **WARNS ONLY** (`exit-code: "0"` — logged for triage without halting hotfixes) |

### Security Alerts & Incident Response
- **Prometheus rules ([observability/alerts.yml](../../observability/alerts.yml)):** `RepeatedAuthFailures` (`> 20` auth failures in 5m), `EnumerationOrUnauthorizedProbeSpike` (`> 25` `401`/`403`/`404` responses in 5m), `HighApiRequestVolumeAnomaly`, `FrontendClientErrorBeaconSpike`, and `CreditLedgerInvariantMismatch`.
- **Alert proof:** Triggered and verified `RepeatedAuthFailures` and `EnumerationOrUnauthorizedProbeSpike` live ([prometheus-security-alerts.png](evidence/prometheus-security-alerts.png)).
- **Response steps:** Documented in [INCIDENT_RESPONSE_RUNBOOK.md](INCIDENT_RESPONSE_RUNBOOK.md) (Triage -> Contain -> Preserve Evidence -> Remediate -> Recover -> Communicate).

---

## 6. Direct Answer: Defending Against AI Browser Agents & Unauthorized Users

> *"If an AI browser agent or an unauthorized user interacts with a web application, how would you determine what they can see, what they can access, what they can extract and what controls would reduce that risk?"*

### 1. Determine What They Can **See** (Client-Exposed Surface)
Assume an AI browser agent or anonymous visitor has **full DevTools access** to everything delivered to the browser: DOM HTML, `/config.js`, minified JavaScript bundles, CSS, client-side route names, error messages, browser storage, and HTTP response headers.
- **How to measure it:** Capture unauthenticated headless browser snapshots, inspect every network request/response in HAR captures, scan shipped JS/HTML for internal URLs or high-entropy strings (`Gitleaks` + bundle grep), and test dotfile paths (`/.env`, `/.git/config`).

### 2. Determine What They Can **Access** (Identity & Authorization Surface)
AI browser agents differ from simple `curl` scrapers because they execute JavaScript, read UI labels, fill forms, and reuse valid browser cookies/tokens to click around or replay APIs directly.
- **How to measure it:** Test three personas—anonymous, Creator A (`Alice`), Creator B (`Bob`), plus `Admin`:
  - Attempt admin endpoints (`/api/admin/overview`) as a creator.
  - Replay `/api/jobs/{id}` across users (IDOR test).
  - Tamper hidden or privileged JSON payload fields (e.g., `role`, `simulate_fail_times`, `user_id`).
  - Query database tables directly as the app DB role without a `WHERE` filter to confirm whether RLS isolates tenants even if API code forgets a predicate.

### 3. Determine What They Can **Extract** (Blast Radius)
Classify exposed artifacts into acceptable public assets (`UI layout`, `/api` base path) versus unauthorized extractions:
- Other creators' job prompts, statuses, or generated videos.
- Admin operational stats, ledger totals, or environment secrets.
- Bulk scraping of catalog/demo outputs or silent exhaustion of paid video/LLM credits.

### 4. Controls That Reduce Risk (Mapped Layer by Layer)
- **Treat the browser as completely untrusted:** Keep all secrets (`JWT_SECRET`, DB credentials, AI provider keys, internal service hostnames, business/billing logic) off the client bundle; expose only relative public config (`apiBaseUrl: "/api"`).
- **Zero-trust authorization + PostgreSQL RLS:** Derive `user_id` strictly from verified server JWT claims, return uniform `404` on foreign object IDs (preventing enumeration), block privileged/test fields (`403`), and enforce PostgreSQL `FORCE ROW LEVEL SECURITY` scoped to `app.current_user_id`.
- **Anti-automation & economic controls (crucial for AI agents):** Pair edge rate limiting (`429`) and WAF blocking (`403`) with Turnstile / managed bot challenges on high-cost flows (`/api/auth/*`, `/api/generate`), strict credit reservations (`accounts.available >= 1`), idempotency keys, and private media storage (`<= 5 min` pre-signed URLs).
- **Detection & rapid containment:** Alert on `RepeatedAuthFailures`, `EnumerationOrUnauthorizedProbeSpike`, and abnormal volume so suspicious sessions can be rate-limited or JWT secrets rotated quickly.

---

## 7. AI Tool Disclosure

AI coding assistance (Gemini / Antigravity) was used to draft security documentation, Nginx/RLS rules, `.github/workflows/security.yml`, and verification scripts. All Before/After SQL privilege audits, cross-tenant RLS isolation checks, Nginx `429`/`403` tests, fault-injection `403` blocks, bundle secret audits, and live firing Prometheus alerts were executed and verified directly against the local Docker Compose stack.
