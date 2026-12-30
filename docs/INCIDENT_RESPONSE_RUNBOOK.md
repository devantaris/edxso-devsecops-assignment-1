# Security & Incident Response Runbook

A quick 6-step field guide when a security alert fires (`RepeatedAuthFailures`, `EnumerationOrUnauthorizedProbeSpike`, `CreditLedgerInvariantMismatch`, or `FrontendGenerateJourneyBroken`).

---

## Step 1: Triage (First 5 Minutes)
- Open **Prometheus Alerts** (`http://127.0.0.1:9090/alerts`) and **Grafana** (`http://127.0.0.1:3000`) to see what actually fired.
- Pick a severity: **SEV-1** if secrets leaked, credit math doesn't balance, or all generations are down; **SEV-2** if Edge is already stopping scrapers/scanners with `429` / `403`.
- Pull recent JSON logs by `request_id` or `job_id`:
  ```powershell
  docker compose logs --since 15m edge api worker reconciler
  ```

## Step 2: Contain (Stop the Bleeding)
- **Bad frontend deploy / `localhost` leak:** Run `.\scripts\rollback.ps1` (or `make rollback`) immediately.
- **Leaked secret or stolen user token:** Rotate `JWT_SECRET` and `APP_DB_PASSWORD` in `.env` and restart `api`, `worker`, `reconciler` (`docker compose up -d`). Rotating `JWT_SECRET` logs out all active tokens immediately.
- **Single-IP scraper or brute force:** Tighten `limit_req` or add `deny <IP>;` in [edge/nginx.conf](../edge/nginx.conf) and run `docker compose exec edge nginx -s reload`.

## Step 3: Save Evidence Before Restarting Everything
- Export recent container logs before wiping containers:
  ```powershell
  docker compose logs --timestamps edge api worker reconciler > "incident_logs_$(Get-Date -Format yyyyMMdd_HHmmss).log"
  ```
- Save a read-only copy of affected `jobs` and `credit_ledger` rows plus current `git rev-parse HEAD`.

## Step 4: Fix the Root Cause
- Patch the code, Nginx rule, or Postgres RLS policy, add a regression check in [verify_part_b.py](../scripts/verify_part_b.py), and let GitHub Actions (`Gitleaks`, `pip-audit`, `Trivy`) scan it.
- Never `UPDATE` or `DELETE` rows in `credit_ledger` - always fix imbalances with the compensating `incident-refund:` script in [POSTMORTEM.md](POSTMORTEM.md#3-practical-plan-to-find-the-312-users--refund-safely).

## Step 5: Recover Cleanly
- Ship the patched image with `.\scripts\deploy.ps1` (which automatically checks `smoke.ps1`).
- Re-run `python scripts/verify_part_a.py` and `python scripts/verify_part_b.py` and watch Grafana for 15 minutes until all alerts turn green.

## Step 6: Communicate Honestly
- Post the short timeline and blast radius internally once containment holds.
- If real customer credits or data were touched, notify affected users plainly with exact times, what happened, and what was refunded - and write a short blameless postmortem within 48 hours.
