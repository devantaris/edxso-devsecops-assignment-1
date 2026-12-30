# Security & Incident Response Runbook

Short 6-step emergency checklist when a security or production alert fires (`RepeatedAuthFailures`, `EnumerationOrUnauthorizedProbeSpike`, `CreditLedgerInvariantMismatch`, or `FrontendGenerateJourneyBroken`).

---

## 1. Triage (first 5 minutes)
- Open Prometheus (`http://127.0.0.1:9090/alerts`) and Grafana (`http://127.0.0.1:3000`) to confirm which alert fired and check if normal user generation is still succeeding.
- Call **SEV-1** if a secret leaked, ledger math disagrees (`CreditLedgerInvariantMismatch > 0`), or all generations are failing; **SEV-2** if Edge is already stopping noisy scraping/scanning with `429` or `403`.
- Pull recent JSON logs by `request_id` or `job_id`:
  ```powershell
  docker compose logs --since 15m edge api worker reconciler
  ```

## 2. Contain (stop the bleeding)
- Bad frontend deploy or `localhost` config leak: run `.\scripts\rollback.ps1` (or `make rollback`) immediately.
- Leaked `JWT_SECRET`, DB password, or compromised session: rotate `JWT_SECRET` and `APP_DB_PASSWORD` in `.env` and restart `api`, `worker`, and `reconciler` (`docker compose up -d`). Changing `JWT_SECRET` invalidates all active tokens right away.
- Active single-IP brute force or scraper: tighten `limit_req` or add `deny <IP>;` in [edge/nginx.conf](../edge/nginx.conf) and run `docker compose exec edge nginx -s reload`.

## 3. Preserve evidence before wiping anything
- Save container and Nginx logs before recreating containers:
  ```powershell
  docker compose logs --timestamps edge api worker reconciler > "incident_logs_$(Get-Date -Format yyyyMMdd_HHmmss).log"
  ```
- Export a read-only copy of affected `jobs` and `credit_ledger` rows and note `git rev-parse HEAD`.

## 4. Remediate the root cause
- Patch the route auth check, Postgres RLS policy, Nginx rule, or vulnerable dependency version.
- Add a regression check in [verify_part_b.py](../scripts/verify_part_b.py) and let [security.yml](../.github/workflows/security.yml) verify Gitleaks, `pip-audit`, and Trivy.
- Never run `UPDATE` or `DELETE` on `credit_ledger` - handle any missed refunds using the compensating `incident-refund:` script in [POSTMORTEM.md](POSTMORTEM.md#3-practical-plan-to-find-affected-users--refund-all-312-credits-safely).

## 5. Recover cleanly
- Ship the patched image with `.\scripts\deploy.ps1` (which runs `smoke.ps1` automatically).
- Run `python scripts/verify_part_a.py` and `python scripts/verify_part_b.py`, and monitor Grafana for 15 minutes until all alerts return to normal.

## 6. Communicate clearly
- Post a short summary internally once containment holds (what broke, exact time window, and who/what was affected).
- If user data or credits were impacted, notify affected users directly with exact timestamps, credits refunded, and what changed, then write a short blameless postmortem within 48 hours.
