# Blameless Incident Postmortem - INC-2026-FICTIONAL-01: Frontend Calling `localhost:8000`

> Fictional incident from the EDXSO assignment brief, analyzed without blame alongside the refund plan and prevention controls built into this repo.

- **Incident ID:** `INC-2026-FICTIONAL-01`
- **Severity:** SEV-1 (100% failure of video generation + unrefunded credit deductions)
- **Window:** Fictional Friday, `10:05 - 14:10 IST` (4 hours 05 minutes)
- **Impact:** 312 failed generation attempts; paid credits deducted without video delivery; sign-ups stayed up so newly onboarded users hit the outage immediately
- **How it was caught:** Customer complaint on WhatsApp at `12:40 IST` (2 hours 35 minutes blind spot)
- **Root cause:** Manual frontend upload shipped a hardcoded `http://localhost:8000/api` endpoint without CI origin checks, post-deploy smoke tests, or synthetic frontend monitoring

---

## 1. Story of Friday Morning (Incremental Timeline)

### 10:05 IST - A manual frontend upload looks fine on the surface
Someone builds and uploads a new frontend release by hand, skipping automated CI checks, staging verification, and any post-deploy smoke test. Static files serve `HTTP 200`, so the site appears normal.

### 10:20 IST - Sign-ups work, every Generate click breaks silently
Fifteen minutes later, new creators register and log in normally. Yet every single click on "Generate Video" fails in the browser.

Because the deployed JS points to `http://localhost:8000/api`, every customer's browser tries calling port `8000` on their own computer instead of EDXSO's backend servers. Worse, credits are still deducted. Wait - how did credits disappear if `/api/generate` never reached the server? That means the legacy flow deducted credits through a separate reachable billing endpoint or client-side pre-charge before the generation request succeeded. My target architecture removes that completely by keeping all credit changes inside the single `POST /api/generate` server transaction.

### 10:20 - 12:40 IST - Two hours of false calm on backend monitors
Inside the team, backend charts look completely healthy. Because broken Generate calls never leave the user's laptop, backend `5xx` error rates stay at `0%`. Sign-ups continue normally, hiding the silent drop in successful jobs.

### 12:40 IST - First alarm comes from WhatsApp
Two hours and thirty-five minutes after the deploy, a paying customer messages WhatsApp saying Generate is broken and their credits were lost. That user message - not an internal alert - starts the response.

### 13:30 IST - Fifty minutes spent ruling out the backend before opening DevTools
With no client-side error beacons or live origin probe, engineers spend ~50 minutes checking database health, workers, and API logs before someone inspects Chrome DevTools on the live frontend and sees network calls failing against `http://localhost:8000/api`.

### 14:10 IST - Manual rollback ends the outage
Forty minutes later, the previous frontend version is uploaded manually. Generation recovers right away after 4 hours 05 minutes, leaving 312 failed attempts whose credits still need careful reconciliation.

---

## 2. Root Causes & Why Detection Took 2h 35m

Root causes (system gaps, not individual mistakes):
1. Manual deploys allowed a local laptop configuration to bypass automated checks.
2. Coupling frontend code to a full dev URL (`localhost:8000`) instead of relative `/api` broke production routing.
3. Splitting credit deductions away from job creation let failed client requests consume user balances.

Detection gaps:
1. Relying only on server `5xx` metrics misses client-side misrouting where zero requests reach your backend.
2. No automated smoke check ran immediately after `10:05 IST` to verify an end-to-end `/api/generate` -> `202` response.
3. No funnel or synthetic probe compared sign-up activity against live generation success.

---

## 3. Practical Plan to Find Affected Users & Refund All 312 Credits Safely

Because requests to `localhost:8000` never hit `/api/generate`, reconciling credits has to avoid missing edge-case users while guaranteeing nobody gets double-refunded. I would run it in four steps:

1. **Snapshot evidence first:** Export `credit_ledger`, `jobs`, auth sign-up logs, and support messages covering `10:00 - 14:30 IST` (`04:30 - 09:00 UTC`) before updating any account row.
2. **Match debits that have no succeeded job inside the outage window (`10:05 - 14:10 IST` = `04:35 - 08:40 UTC`):**
   ```sql
   SELECT d.user_id,
          u.email,
          d.id         AS debit_entry_id,
          d.amount     AS debited_credits,
          d.created_at AS debited_at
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
3. **Dry-run the totals and cross-check WhatsApp tickets:** Compare `count(*)` and `sum(debited_credits)` against the `312` reported failures and check boundary timestamps around `10:05` and `14:10 IST` before writing anything.
4. **Apply idempotent append-only refunds (`LedgerSwitch` pattern):** In one transaction per batch, insert compensating `'grant'`/`'refund'` ledger entries keyed by unique `reference = 'incident-refund:' || debit_entry_id` (`ON CONFLICT (reference) DO NOTHING RETURNING id`) and only increment `accounts.available` for inserted rows. If a script retries mid-batch, unique keys prevent double refunds. Verify final balances and send a direct apology email listing the exact refunded credits.

---

## 4. Controls, Tests & Alerts That Prevent or Shorten This Incident

- **CI frontend origin check ([security.yml](../.github/workflows/security.yml)):** Fails the build immediately if `frontend/` contains `http://localhost` or `127.0.0.1`, blocking the bad artifact before deploy.
- **Relative `/api` runtime config ([config.js](../frontend/config.js)):** Served with `Cache-Control: no-store` so frontend builds work behind any domain without hardcoded hosts.
- **Tag-based deploy + smoke auto-rollback ([deploy.ps1](../scripts/deploy.ps1)):** Tests live `/config.js`, login, and `POST /api/generate` right after deploy and rolls back to `.last_deployed_tag` automatically if anything fails.
- **Synthetic origin probe (`probe/probe.py` + `FrontendGenerateJourneyBroken`):** Checks the live served JS bundle every 20s and runs an end-to-end test generation. In my live simulation ([verify_incident_alert.py](../scripts/verify_incident_alert.py)), deploying `http://localhost:8000/api` triggered Prometheus firing in **70.3 seconds** instead of 2h 35m.
- **Browser failure beacon (`POST /api/telemetry/client-error`):** Reports client-side network failures even when requests never hit `/api/generate`.

---

## 5. Corrective Action Plan

| ID | Action | Owner | Priority | Done Criteria |
|---|---|---|---|---|
| **CAP-1** | Replace manual uploads with SHA-tagged deploys + auto smoke rollback | Platform / DevOps Lead | **P0** | Broken tag reverts to previous `IMAGE_TAG` automatically in `<1 min` |
| **CAP-2** | Enforce relative `/api` config + CI gate rejecting `localhost` URLs | Frontend Lead | **P0** | CI fails immediately if `localhost` appears in `frontend/` |
| **CAP-3** | Reconcile and idempotently refund all 312 failed debits | Backend / Payments Owner | **P0** | Dry run matches 312; unique `incident-refund:` keys stop double refunds |
| **CAP-4** | Lock all credit moves inside atomic `POST /api/generate` + worker settlement | Backend Lead | **P0** | Unreachable API or crashed renders result in `0` net credit loss |
| **CAP-5** | Keep `probe` + `FrontendGenerateJourneyBroken` + client beacon active | SRE Owner | **P1** | Origin leak fires alert in `<90s` (`70.3s` measured) |
| **CAP-6** | Protect `main` with CI approvals (no ad-hoc Friday production pushes) | Engineering Manager | **P2** | Branch protection requires green checks before tag promotion |

*Note: Postmortem timeline analysis, SQL refund plan, and alert design are my own work; see [README.md](../README.md#ai-disclosure) for AI assistance details.*
