# Incident Postmortem - INC-2026-FICTIONAL-01: Production Frontend Calling `localhost:8000`

> **Note:** Fictional incident from the EDXSO assessment brief, written as a blameless timeline plus our target credit-refund and prevention plan.

**At a glance:** Fictional Friday · `10:05 – 14:10 IST` (`4h 05m`) · **312 failed video jobs** with credits lost · Detected via customer WhatsApp at `12:40 IST` (`2h 35m` silent gap).

---

## 1. The Story of Friday Morning (Step by Step)

### `10:05 IST` - A manual upload looks fine at first
Someone uploads a new frontend bundle manually - no automated CI check, no staging test, no post-deploy smoke test. The page loads with `HTTP 200`, so nobody worries.

### `10:20 IST` - New users sign up fine, every Generate click breaks silently
Fifteen minutes later, sign-ups and dashboards still work. Yet **every click on "Generate Video" fails in the customer's browser.**

Why? The uploaded bundle pointed to `http://localhost:8000/api`. So every customer's laptop tried asking *port 8000 on their own computer* to make the video - which failed right away. Even worse, **credits still got subtracted**. Wait - how can credits vanish if the request never reached `/api/generate`? Only if credits were deducted separately on the client/billing side before the render ever succeeded (an assumption our new design eliminates completely).

### `10:20 – 12:40 IST` - Two hours of total silence on monitors
Inside EDXSO, every dashboard looks calm. Because browsers called `localhost:8000`, **zero broken traffic hit our backend servers**, so API `5xx` errors stayed at `0%`. Sign-ups kept going up, masking the outage.

### `12:40 IST` - First alarm comes from WhatsApp
Two hours and thirty-five minutes later, a paying customer messages **WhatsApp** saying Generate is broken and their credits are gone. That is how the team finds out about a SEV-1 outage.

### `13:30 IST` - Fifty minutes of checking the backend before opening DevTools
With no client error beacons or origin probe, engineers spend ~50 minutes ruling out backend and database issues until someone checks Chrome DevTools on the live site and spots requests going to `localhost:8000`.

### `14:10 IST` - Manual rollback stops the bleeding
They upload the previous frontend bundle. Video generation recovers right away after **4h 05m**, leaving **312 users** waiting for refunds.

---

## 2. Why It Happened & Why Monitors Missed It

1. **Manual deploys skipped basic checks:** No CI script rejected `localhost`, and nobody ran a smoke check after upload.
2. **Hardcoded URLs drifted:** Using a full dev URL instead of relative `/api` let a laptop setting break production.
3. **Blind backend monitoring:** Server-side `5xx` errors stay `0%` when user browsers can't even reach your server.
4. **Credits weren't tied to the job transaction:** Deducting credits separately meant failed requests still burned user balances.

---

## 3. Practical Plan to Find the 312 Users & Refund Safely

We run reconciliation in 4 safe steps so nobody gets skipped or refunded twice:

1. **Freeze a snapshot first:** Export `credit_ledger`, `jobs`, and auth logs for `10:00 – 14:30 IST` (`04:30 – 09:00 UTC`) before touching any balance.
2. **Find debits with no completed video (`10:05 – 14:10 IST` = `04:35 – 08:40 UTC`):**
   ```sql
   SELECT d.user_id, u.email, d.id AS debit_entry_id, d.amount AS debited_credits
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
3. **Dry-run the count:** Verify the matched count matches the `312` failed attempts plus any WhatsApp edge tickets.
4. **Issue idempotent refunds (`LedgerSwitch` style):** Insert `'grant'`/`'refund'` rows keyed by `reference = 'incident-refund:' || debit_entry_id` (`ON CONFLICT DO NOTHING`) and update `accounts.available` in the same transaction. Running it twice can never double-refund.

---

## 4. Action Plan (`CAP-1`..`CAP-6`) & What Blocks a Replay Now

| ID | Action | Owner | Priority | What proves it's fixed |
|---|---|---|---|---|
| **CAP-1** | Stop manual uploads; deploy by git tag with auto smoke + rollback | DevOps Lead | **P0** | Bad deploys auto-revert in `<1 min` ([deploy.ps1](../scripts/deploy.ps1)) |
| **CAP-2** | Switch frontend to relative `/api` + fail CI if `localhost` appears | Frontend Lead | **P0** | CI rejects `localhost` before merge ([security.yml](../.github/workflows/security.yml)) |
| **CAP-3** | Reconcile & idempotently refund all `312` debits | Backend / Payments | **P0** | Count = `312`, zero double refunds |
| **CAP-4** | Only reserve/capture credits inside `POST /api/generate` + worker | Backend Lead | **P0** | Unreachable API or crashed jobs lose `0` credits |
| **CAP-5** | Keep live origin `probe` + browser failure beacon running | SRE Owner | **P1** | Caught simulated `localhost:8000` break in **`70.3s`** |
| **CAP-6** | Require CI approval on `main` (no direct Friday pushes) | Eng Manager | **P2** | Protected branch workflow |
