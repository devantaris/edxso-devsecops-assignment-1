# Incident Postmortem — INC-2026-FICTIONAL-01: Production Frontend Calling `localhost:8000`

> **Note:** Fictional incident from the EDXSO assessment brief, analyzed blamelessly using the target studio architecture.

| Field | Detail |
|---|---|
| **Incident ID** | `INC-2026-FICTIONAL-01` |
| **Severity** | SEV-1 (100% failure of core video generation workflow + unrefunded credit loss) |
| **Date / Duration** | Fictional Friday · `10:05 IST – 14:10 IST` (**4 hours 05 minutes**) |
| **Customer Impact** | **312 failed video generations**; paid credits deducted without video delivery; sign-ups stayed up and kept onboarding affected users |
| **Detection Method** | Customer complaint via WhatsApp at `12:40 IST` (**2 hours 35 minutes** after deploy) |
| **Primary Cause** | Manual Friday frontend deployment shipped a build pointing to `http://localhost:8000/api` with no CI origin check, automated smoke test, or synthetic journey alert |

---

## 1. The Story of Friday Morning (Incremental Timeline)

### 10:05 IST — A routine manual upload that looked harmless
It starts quietly on a Friday morning. A teammate deploys a new version of the web frontend manually—no automated CI build pipeline, no staging promotion gate, and no post-deploy smoke test. Because the static HTML/JS bundle loads cleanly in the browser (`HTTP 200`), nothing looks broken on the surface.

### 10:20 IST — New users arrive, every Generate click breaks silently
Fifteen minutes in, new creators are still signing up normally. The login screen works, dashboards open, and forms submit. Yet **every single click on "Generate Video" fails in the user's browser**.

Why? The shipped frontend bundle contains a local development API URL: `http://localhost:8000/api`. When a creator clicks Generate from their laptop or school computer, their browser tries to reach port `8000` *on their own personal machine* instead of EDXSO's backend servers. The browser connection drops immediately.

Worse, **credits are still deducted**. Why did that happen if `/api/generate` never reached the server? That points to a major architectural flaw in the legacy flow: credit deduction was triggered either via a separate client-side/billing endpoint that *was* reachable, or optimistically before the generation request succeeded. Either way, customers lose credits and get no video.

### 10:20 to 12:40 IST — Two hours of silence on the team's monitors
Inside EDXSO, nobody knows anything is wrong. Why?
- **Backend error dashboards look completely calm.** Because browsers are calling `http://localhost:8000/api`, zero broken `/api/generate` requests ever reach EDXSO's production API servers—meaning API `5xx` error rate stays at `0%`.
- **Sign-ups keep flowing**, making overall site traffic appear normal.
- **There is no synthetic browser/origin check** testing the actual click path from the live frontend, nor any alert comparing sign-ups against successful job creations.

### 12:40 IST — The alarm arrives on WhatsApp
Two hours and thirty-five minutes after the bad deploy, a paying customer messages the team on **WhatsApp** to say video generation is broken and their credits vanished. That customer report—not an internal monitor—is the first signal of a SEV-1 outage.

### 13:30 IST — Fifty minutes of guesswork ends in DevTools
Without structured client-error beacons or correlation IDs tying user sessions to backend jobs, engineers spend ~50 minutes ruling out backend outages, database locks, and queue stalls before someone opens browser DevTools on the live site and spots the network call failing against `http://localhost:8000/api`.

### 14:10 IST — Manual rollback and 312 unrefunded jobs
Forty minutes later, the previous frontend version is restored manually. Generation recovers immediately, leaving behind **4 hours 05 minutes** of downtime, **312 failed generation attempts**, frustrated new sign-ups, and an unreconciled credit debt that still needs manual cleanup.

---

## 2. Root Cause & Detection Gap Analysis

### Root Causes (Systemic, Not Individual)
1. **Manual deployment bypassed build hygiene:** Pushing a hand-built local artifact allowed a developer machine setting (`http://localhost:8000/api`) into production.
2. **Non-relative API configuration:** Coupling frontend builds to a hardcoded host/port instead of relative `/api` routing (or an origin-validated `/config.js`) meant environment drift broke the entire product.
3. **Split / unsafe credit deduction:** Charging credits outside an atomic server-side job creation transaction allowed failed client requests to burn user balances.

### Why Detection Took 2 Hours 35 Minutes
1. **Monitoring blind spot (`API 5xx` cannot see client-side misrouting):** When requests never leave the user's browser for your server, server-side error metrics stay flat at `0`.
2. **No post-deploy smoke test:** Nobody ran an automated check right after `10:05 IST` to verify the live bundle actually calls the production API and returns `202 Accepted`.
3. **No funnel-drop or synthetic alert:** Sign-ups continued normally while completed generations dropped to zero, yet no alert monitored that divergence.

---

## 3. Practical Plan to Identify Affected Users & Refund Credits Safely

To avoid double-refunding anyone or missing partial failures across the `10:05 – 14:10 IST` (`04:35 – 08:40 UTC`) outage window, reconciliation runs in five strict steps:

### Step 1: Freeze & Snapshot Evidence
Export the billing/credit transaction logs, failed job table rows (if any reached another service), and auth sign-up logs for `10:00 – 14:30 IST` into an immutable audit table/CSV before mutating balances.

### Step 2: Build the Verified Affected-Cohort List
Because requests to `localhost:8000` never hit `/api/generate`, identify affected users by cross-checking two signals inside the `10:05 – 14:10 IST` window:
```sql
-- Find every credit debit during the incident window that has no matching completed video job.
-- Uses UTC bounds matching 10:05–14:10 IST (UTC+5:30).
SELECT d.user_id,
       u.email,
       d.id          AS debit_entry_id,
       d.amount      AS debited_credits,
       d.created_at  AS debited_at
FROM credit_ledger d
JOIN users u ON u.id = d.user_id
LEFT JOIN jobs j
  ON j.user_id = d.user_id
 AND j.created_at BETWEEN d.created_at - interval '2 minutes'
                      AND d.created_at + interval '2 minutes'
 AND j.status = 'succeeded'
LEFT JOIN credit_ledger r
  ON r.reference = 'incident-refund:' || d.id::text
WHERE d.entry_type IN ('debit', 'capture', 'reserve')
  AND d.created_at BETWEEN '2026-01-02T04:35:00Z' AND '2026-01-02T08:40:00Z'
  AND j.id IS NULL
  AND r.id IS NULL;
```
Confirm the row count matches the `312` reported failed generations (and check WhatsApp support tickets against this list so edge cases around `10:05` or `14:10` are included).

### Step 3: Dry-Run Totals Before Writing
Run the aggregate (`SELECT count(*), sum(debited_credits)`) and verify total refund liability against the finance/support report before executing any balance update.

### Step 4: Idempotent, Append-Only Refund Execution
Never overwrite historical rows. For each row in the verified cohort inside a single transaction per batch:
1. Insert a compensating `'grant'` / `'refund'` row in `credit_ledger` with unique business key `reference = 'incident-refund:' || debit_entry_id`.
2. Only if that insert succeeds (`ON CONFLICT (reference) DO NOTHING RETURNING id`), increment `accounts.available = available + debited_credits`.
Running this script twice is safe: the unique `reference` constraint guarantees zero double refunds.

### Step 5: Verify & Notify Transparently
Run an invariant query confirming every affected user's post-refund balance equals `grants - completed_renders`, then send a clear apology email to affected accounts noting the exact refunded credit count and time window.

---

## 4. Controls, Tests & Alerts That Would Have Prevented or Shortened It

| Layer | Specific Control | How It Helps |
|---|---|---|
| **Build / CI Gate** | Fail CI if built JS/HTML or `/config.js` contains `localhost` or `127.0.0.1` | **Prevents** the bad artifact from ever leaving GitHub Actions |
| **Frontend Routing** | Use relative `/api` path via runtime `/config.js` rather than hardcoded host URLs | **Eliminates** local-vs-prod domain drift completely |
| **Post-Deploy Smoke Gate** | Automated `deploy` script runs `smoke` test (`login → POST /api/generate → GET /api/jobs/{id}`) and auto-rolls back on failure | **Catches & rolls back** broken deploys in **<30 seconds** |
| **Synthetic Origin Alert** | `probe` inspects live served JS for `localhost` and submits a periodic test generation; fires `FrontendGenerateJourneyBroken` | **Detected our simulated `localhost:8000` incident in `70.3s`** (vs. 2h 35m via WhatsApp) |
| **Atomic Credit Escrow** | Move credit updates strictly inside `POST /api/generate` (`reserve` → `capture` only on success) | **Guarantees** unreachable or failed requests lose **0 credits** |

---

## 5. Corrective Action Plan

| ID | Action | Owner | Priority | Verification Criteria |
|---|---|---|---|---|
| **CAP-1** | Remove manual Friday deploys; deploy exclusively via automated tag/SHA workflow with post-deploy smoke test + auto-rollback (`scripts/deploy.ps1` / `.sh`) | Platform / DevOps Lead | **P0** | Deploying a broken tag automatically reverts to previous `IMAGE_TAG` within 1 minute |
| **CAP-2** | Enforce relative `/api` configuration (`frontend/config.js`) and add CI release gate rejecting `localhost` / `127.0.0.1` in frontend assets | Frontend Lead | **P0** | CI security workflow fails immediately when `localhost:8000` is present in `frontend/` |
| **CAP-3** | Reconcile and idempotently refund all 312 affected user credits using unique `incident-refund:<id>` references + audit query | Backend / Payments Owner | **P0** | `312` failed debits matched, refunded once, and ledger invariant balances to `0` |
| **CAP-4** | Consolidate all credit reservation/capture into `POST /api/generate` + append-only `credit_ledger` (`LedgerSwitch` pattern); prohibit frontend-triggered billing debits | Backend Lead | **P0** | Unreachable API or failed worker retries result in `0` net credit deductions |
| **CAP-5** | Keep `probe` + Prometheus alert `FrontendGenerateJourneyBroken` + browser `sendBeacon` error telemetry active in production | SRE / Observability Owner | **P1** | Simulated origin break triggers `firing` state in `<90s` (measured `70.3s`) |
| **CAP-6** | Add a Friday/pre-weekend deploy freeze policy for non-emergency manual releases without CI approval | Engineering Manager | **P2** | Branch protection & CI gates required before production tag promotion |

---

## 6. Key Lessons

- **A green server dashboard does not mean the customer's browser works.** Always pair backend server metrics with an outside-in synthetic probe and client error beacon.
- **Never charge money on the client side of an unreliable boundary.** Credits should only move inside an atomic server transaction backed by an idempotent ledger.
