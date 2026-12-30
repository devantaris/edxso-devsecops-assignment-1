# Application Security Review & DevSecOps Report (Part B)

> Scope notice: I tested only my local Docker Compose stack (`http://localhost:8080`) using synthetic `@fictional.edxso.demo` accounts. Zero tests ran against live `edxso.com` or any third-party system.

Diagrams: [Trust Boundaries](diagrams/security-trust-boundaries.png) | [Visual Security Assessment](diagrams/security-assessment.png)

---

## 1. Attack-Surface Map

Here is every door into the application and who is trusted at each layer:

- **Public Edge (`edge/nginx.conf`, port `:8080`):** Serves static SPA files (`index.html`, `app.js`, `styles.css`, `config.js`) and proxies `/api/*` while setting `X-Request-Id`.
- **Unauthenticated endpoints:** `GET /api/health`, `POST /api/auth/register` (hardcodes `role = 'creator'`), `POST /api/auth/login` (`pbkdf2_sha256` with 200k iterations), and `POST /api/telemetry/client-error`.
- **Creator endpoints (Bearer HS256 JWT):** `GET /api/me`, `POST /api/generate`, `GET /api/jobs`, `GET /api/jobs/{job_id}`.
- **Admin endpoint (`role = 'admin'` only):** `GET /api/admin/overview` for aggregate job counts and credit ledger balance checks.
- **Internal services (`internal: true` network, no host ports):** `api` (`:8000` + `/metrics`), Celery `worker`, `reconciler`, `postgres:16`, and `redis:7`.
- **File storage & external APIs (local demo vs production):** This local demo stores synthetic metadata in Postgres and simulates renders with `sleep` (zero external API keys). In production, rendered MP4s belong in a private S3/R2 bucket accessed via short-lived (`<= 5 min`) pre-signed URLs checked against `jobs.user_id`, with AI provider keys kept strictly inside worker env vars.

---

## 2. Frontend Bundle & Traffic Check (Public Config vs True Secrets)

Anything Nginx serves to the browser is readable by any visitor or AI agent opening DevTools.

- **Public configuration (safe in client):** `frontend/config.js` exposes only `apiBaseUrl: "/api"` and `environmentLabel: "Fictional Assessment Demo"` (`Cache-Control: no-store`). Endpoint names like `/api/generate` are normal public routes.
- **True secrets (must stay server-only):** `JWT_SECRET`, `POSTGRES_PASSWORD`, `APP_DB_PASSWORD`, `DEMO_USER_PASSWORD`, `ALLOW_FAULT_INJECTION`, internal service hostnames, and external AI billing keys.
- **Live check:** Inspecting served `/`, `/config.js`, and `/app.js` in [verify_part_b.py](../scripts/verify_part_b.py) confirmed `leaked_secrets=0` and `has_localhost=False`.

---

## 3. Findings Register, Fixes & Before/After Retests

I ran a baseline check first to capture pre-fix weaknesses ([part_b_before.txt](evidence/part_b_before.txt)), implemented the fixes below, and retested against the hardened stack ([part_b_after.txt](evidence/part_b_after.txt)).

| ID | Severity | Affected Asset | Before Evidence | Business Impact | Fix & Owner | Retest Result (After) |
|---|---|---|---|---|---|---|
| **F-01** | High | Postgres (`accounts`, `jobs`, `credit_ledger`) | App connected as superuser `edxso_admin` (`usesuper=t`), `rowsecurity=f`; 53 users visible without `WHERE` | One missing `WHERE` filter leaks all customer prompts, job statuses, and balances | Added `edxso_app` role (`NOBYPASSRLS`) + `FORCE ROW LEVEL SECURITY` scoped by `app.current_user_id` (Owner: Backend / DB) | **CLOSED** - 0 rows unset; Alice sees only her 15 jobs (0 of Bob's); `DELETE` rejected |
| **F-02** | High | Edge proxy (`edge/nginx.conf`, `:8080`) | 30/30 rapid `/api/health` hits returned `200`; `/.env` and SQLi returned `200`; CSP header missing | Lets bots scrape data unchecked, probe hidden files, and increases XSS risk | Added `limit_req` (`2r/s` auth, `10r/s` API -> `429`), dotfile/SQLi/XSS/scanner `403` blocks, and strict CSP (Owner: Infra / Edge) | **CLOSED** - 45-hit burst throttled 28 (`429`); `/.env`, `/.git/config`, SQLi, XSS, `sqlmap` all `403`; CSP present |
| **F-03** | Medium | API (`POST /api/generate`) | Normal creator tokens could submit `simulate_fail_times=2` | Any user could force retries and jam worker capacity deliberately | Set `ALLOW_FAULT_INJECTION=false` by default and restrict `simulate_fail_times > 0` to admins (Owner: Backend) | **CLOSED** - Creator Alice `simulate_fail_times=2` returns `403 Forbidden` |
| **F-04** | Low | API AuthZ (`/jobs/{id}`, `/admin/overview`) | Tested horizontal IDOR and admin route with Alice and Bob | Unauthorized read of another user's brief or internal ops metrics | Derives `user_id` from JWT `sub`, requires admin role on `/admin/*`, returns `404` on foreign jobs (Owner: Backend) | **PASS** - Alice `/api/admin/overview` -> `403`; Bob -> Alice's job -> `404` |
| **F-05** | Info | Media storage & local TLS | Local demo returns simulated metadata over HTTP (`:8080`) | Real video renders need encrypted transport and non-public object storage | Production path: TLS + Cloudflare Turnstile + private S3/R2 bucket with `<= 5 min` pre-signed URLs (Owner: Architecture) | **DOCUMENTED** as local free-tier limitation |

### Walkthrough of the fixes and bugs I hit along the way

### Finding F-01 (High): API connected as Postgres superuser with RLS disabled - CLOSED
- **Before:** All containers connected as superuser `edxso_admin` (`usesuper = t`), and `rowsecurity` was `f` across `accounts`, `credit_ledger`, `jobs`, and `users`. A single query without a `WHERE user_id = ...` filter exposed all **53 distinct users' jobs**.
- **Fix I applied ([002_rls_least_privilege.sql](../db/init/002_rls_least_privilege.sql), [db.py](../backend/app/db.py), [seed.py](../backend/app/seed.py)):** Created least-privilege role `edxso_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`), revoked `UPDATE`/`DELETE`/`TRUNCATE` on `credit_ledger`, and enabled `FORCE ROW LEVEL SECURITY` on `accounts`, `jobs`, and `credit_ledger` scoped to `app.current_user_id`. User routes use `get_user_conn(user_id)`; trusted worker/reconciler/login paths use `get_system_conn()`.
- **Debug note:** My first verification run returned `0` rows even with Alice's ID set because parsing `psql` output grabbed the `"----"` table header separator line as a UUID. Switching lookup queries to `psql -tAc` fixed the test script cleanly.
- **After retest:** `edxso_app` verified `rolsuper = f, rolbypassrls = f`. Querying `jobs` with no session user returns **`0` rows**. Setting Alice's UUID returns Alice's **`15` jobs (`distinct_users_visible_to_alice = 1`, `bobs_jobs_visible_to_alice = 0`)**. Running `DELETE FROM credit_ledger WHERE id = 1` fails with `ERROR: permission denied for table credit_ledger`.

### Finding F-02 (High): Missing Edge rate limits, WAF filters & CSP headers - CLOSED
- **Before (controlled scraping test before hardening):** Firing 30 rapid requests to `/api/health` returned **30 / 30 `200 OK`**. Probing `GET /.env` returned `200` (SPA `try_files` served `index.html`), a `UNION SELECT` query returned `200`, and `Content-Security-Policy` was missing.
- **Fix I applied ([edge/nginx.conf](../edge/nginx.conf)):** Configured tiered `limit_req` token buckets returning `429` (`auth_limit` `2r/s burst=5`, `api_limit` `10r/s burst=15`), `403` blocks for dotfiles (`/.env`, `/.git`), scanner UAs (`sqlmap`, `nikto`, `nmap`, `masscan`, `gobuster`, `dirbuster`, `scrapy`, `wfuzz`), and SQLi/XSS/traversal patterns, plus `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and `Permissions-Policy`.
- **After retest:** Firing 45 concurrent requests returned `200=17` and **`429_throttled=28`**. Probes for `/.env`, `/.git/config`, `UNION SELECT`, `<script>alert(1)</script>`, and `sqlmap/1.7` all returned **`403`**. `Content-Security-Policy` and `X-Frame-Options: DENY` were present on `/`.
- **What Edge controls can vs cannot stop (honest limitation):** Nginx (or Cloudflare free WAF) stops single-IP bursts, noisy scanners, dotfile leaks, and basic inline XSS. It **cannot** stop a slow scraper rotating residential proxies under `2 req/s` per IP, nor a logged-in script replaying its own valid JWT. Those require Cloudflare Turnstile + backend AuthZ, RLS, and credit quotas.

### Finding F-03 (Medium) & F-04 (Low Verified): Fault-injection gate, RBAC & IDOR - CLOSED / PASS
- **Before:** Any creator could send `simulate_fail_times: 1..5` to `POST /api/generate` and intentionally occupy worker retries.
- **Fix & retest:** Defaulted `ALLOW_FAULT_INJECTION=false` ([.env.example](../.env.example), [main.py](../backend/app/main.py)) so non-admin fault injection returns `403`. Verified live: Alice `simulate_fail_times=2` -> **`403`**, Alice `GET /api/admin/overview` -> **`403`**, and Bob `GET /api/jobs/{alice_job_id}` -> **`404`**.

### Finding F-05 (Info - Documented local limitation)
Local Compose runs over HTTP (`:8080`) with simulated renders instead of real MP4 files. Production requires TLS at Cloudflare plus private S3/R2 buckets using short-lived pre-signed URLs checked against `jobs.user_id`.

---

## 4. DevSecOps CI/CD Gates & Live Security Alerts

I defined the release-gate rules and implemented them in [security.yml](../.github/workflows/security.yml) (running on pushes and PRs to `main`):

| Check | Policy | What it guards |
|---|---|---|
| Gitleaks (`fetch-depth: 0`), tracked `.env` check, frontend `localhost` grep | **BLOCKS RELEASE** (`exit 1`) | Stops committed secrets and Friday `localhost:8000` regressions |
| `py_compile`, `docker compose config`, `pip-audit` | **BLOCKS RELEASE** (`exit 1`) | Stops broken configs and known fixable Python CVEs |
| Trivy container scan (`CRITICAL` CVEs) on backend & probe images | **BLOCKS RELEASE** (`exit 1`) | Prevents shipping critical OS/library vulnerabilities |
| Trivy container scan (`HIGH`, `MEDIUM` CVEs) | **WARNS ONLY** (`exit 0`) | Surfaces non-critical distro CVEs for patching without halting hotfixes |

When I pushed the workflow, CI caught two real issues right away: `pip-audit` flagged 36 CVEs in `pyjwt==2.10.1` and `starlette==0.41.3`, and `aquasecurity/trivy-action@0.28.0` wasn't a valid tag format. Upgrading to `fastapi==0.170.4` and `PyJWT==2.15.1` cleared `pip-audit` (`No known vulnerabilities found`), switching to `@v0.36.0` fixed Trivy, and GitHub Actions went green (`52730320193`, followed by `#5` `52854823649` on `38e3ff8`).

At runtime, [alerts.yml](../observability/alerts.yml) configures `RepeatedAuthFailures`, `EnumerationOrUnauthorizedProbeSpike`, `HighApiRequestVolumeAnomaly`, and `FrontendClientErrorBeaconSpike`. Sending `28` bad-token `401` hits and `28` missing-job `404` probes triggered **`RepeatedAuthFailures`** and **`EnumerationOrUnauthorizedProbeSpike`** live in Prometheus ([prometheus-security-alerts.png](evidence/prometheus-security-alerts.png)). Emergency response steps live in [INCIDENT_RESPONSE_RUNBOOK.md](INCIDENT_RESPONSE_RUNBOOK.md).

---

## 5. Answering the Brief: AI Browser Agents & Unauthorized Users

> Question from Page 5: *"If an AI browser agent or an unauthorized user interacts with a web application, how would you determine what they can see, what they can access, what they can extract and what controls would reduce that risk?"*

An AI browser agent works like a user with Chrome DevTools open on every click and scriptable speed. Here is how I measure and cut that risk step by step:

1. **Determine what they can see:** Everything sent to the browser - HTML, CSS, `/config.js`, JS files, DOM text, error messages, and API JSON - is readable. I inspect unauthenticated DevTools/HAR traffic, grep shipped bundles for internal hostnames or high-entropy keys (`Gitleaks`), and check sensitive paths (`/.env`, `/.git`).
2. **Determine what they can access:** Unlike basic `curl` scripts, browser agents execute JS and carry real session tokens. I test every endpoint across anonymous, Creator A (`Alice`), Creator B (`Bob`), and `Admin`, tamper payload fields (`simulate_fail_times`, foreign `job_id`s), and run direct SQL without `WHERE` filters as the app DB user.
3. **Determine what they can extract:** Separate harmless public info (`/api` base path) from high-impact leaks: other creators' job prompts or MP4s (IDOR), admin totals (RBAC bypass), secrets, bulk scraping of demo content, or silent burning of paid compute/credits.
4. **Controls that actually reduce risk:**
   - Treat the client as untrusted: keep secrets, AI prompts, and billing rules off the frontend; expose only relative `/api`.
   - Enforce authZ on every layer: derive `user_id` strictly from verified JWTs, return uniform `404` on foreign IDs, keep `ALLOW_FAULT_INJECTION=false`, and enforce Postgres `FORCE ROW LEVEL SECURITY` (`edxso_app`) so missed `WHERE` clauses still return `0` rows.
   - Slow down automated agents and protect money: combine Nginx/Cloudflare rate limits (`429`) and WAF rules (`403`) with Turnstile on signup/login/generate in prod, require `accounts.available >= 1` + `Idempotency-Key`, and serve media exclusively via private short-lived (`<= 5 min`) pre-signed URLs.
   - Monitor probes: alert on `RepeatedAuthFailures` and `EnumerationOrUnauthorizedProbeSpike` so abusive tokens/IPs can be rotated or blocked quickly.

---

## 6. AI Tool Disclosure

Every security requirement, attack-surface map, Postgres RLS rule policy, Nginx rate-limit/WAF rule policy, fault-injection gate decision, GitHub Actions blocking/warning policy, and all live verification tests were designed and executed by me. I used **Gemini / Antigravity** (and the **impeccable** skill for UI styling) only as an assistant to clean up markdown docs, arrange code, finalize YAML/config syntax, and draft boilerplate test helpers. Every Before/After SQL query, RLS isolation check, `429`/`403` burst test, `pip-audit` fix, CI run (`52730320193`), and firing Prometheus alert screenshot was run and verified by me.
