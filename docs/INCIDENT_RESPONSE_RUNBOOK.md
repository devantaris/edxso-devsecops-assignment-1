# Security & Operational Incident Response Runbook

> **Scope:** Concise 6-phase emergency playbook for `EDXSO AI Content Studio` covering unauthorized access, credential exposure, scraping abuse, and bad deployments.

---

## 1. Triage (First 5 Minutes)
- **Confirm the signal:** Check Prometheus (`http://127.0.0.1:9090/alerts`) and Grafana (`http://127.0.0.1:3000`) to see which rule fired (`RepeatedAuthFailures`, `EnumerationOrUnauthorizedProbeSpike`, `CreditLedgerInvariantMismatch`, or `FrontendGenerateJourneyBroken`).
- **Assign severity:**
  - **SEV-1:** Active data exposure, leaked secret, `CreditLedgerInvariantMismatch > 0`, or 100% generation outage.
  - **SEV-2:** High-rate scraping/brute-force blocked by `429`/`403` at edge without data loss, or single-user abuse.
- **Query recent structured logs** using `request_id` or `job_id`:
  ```powershell
  docker compose logs --since 15m edge api worker reconciler
  ```

## 2. Contain (Stop the Bleeding)
- **Bad frontend/app deploy (`localhost` leak or broken route):** Roll back immediately (`.\scripts\rollback.ps1` / `make rollback`).
- **Credential or token compromise:** Rotate `JWT_SECRET` and `APP_DB_PASSWORD` in `.env`, then restart `api`, `worker`, and `reconciler` (`docker compose up -d`). Rotating `JWT_SECRET` instantly invalidates all active bearer tokens.
- **Active scraping / brute force from specific IP or subnet:** Tighten `limit_req` or add `deny <IP>;` inside `edge/nginx.conf` and reload Nginx (`docker compose exec edge nginx -s reload`).
- **Suspicious DB activity:** Keep `postgres` isolated on `internal: true`; revoke temporary sessions or pause `worker` if jobs are draining erroneously.

## 3. Preserve Evidence (Before Cleaning Up)
- **Never delete logs or destroy containers first.** Export recent JSON logs and Nginx access logs to an immutable timestamped archive:
  ```powershell
  docker compose logs --timestamps edge api worker reconciler > "incident_logs_$(Get-Date -Format yyyyMMdd_HHmmss).log"
  ```
- Export a read-only snapshot of `jobs` and `credit_ledger` rows around the incident window via `pg_dump` / `psql`.
- Record the active Git SHA (`git rev-parse HEAD`) and container image digests (`docker compose images`).

## 4. Remediate
- **Code/config vulnerability:** Fix root cause (e.g., RLS policy gap, missing route auth check, or exposed config), add a regression test to `scripts/verify_part_b.py`, and let `.github/workflows/security.yml` validate before merging.
- **Dependency or container CVE:** Bump pinned version in `backend/requirements.txt` or base image tag in `Dockerfile` and re-run `Trivy` / `pip-audit`.
- **Credit ledger discrepancy:** Follow the idempotent audit and compensating `credit_ledger` grant workflow in [POSTMORTEM.md](POSTMORTEM.md#3-practical-plan-to-identify-affected-users--refund-credits-safely); never run `UPDATE`/`DELETE` on `credit_ledger`.

## 5. Recover
- Deploy the patched, scanned build via `.\scripts\deploy.ps1` (which automatically executes `smoke.ps1`).
- Run `python scripts/verify_part_a.py` and `python scripts/verify_part_b.py` to confirm reliability and security controls pass.
- Watch Grafana for 15 minutes to verify alerts return to `Normal`, `studio_live_workers` is green, and `studio_credit_ledger_invariant_mismatch == 0`.

## 6. Communicate
- **Internal:** Post timeline, containment status, and blast radius in the engineering incident channel once containment is verified.
- **Users / Stakeholders:** If any customer data or paid credits were impacted, notify affected accounts promptly with exact timestamps, actions taken (e.g., tokens rotated / credits refunded), and what changed to prevent recurrence.
- **Follow-up:** Open a blameless postmortem within 48 hours following [POSTMORTEM.md](POSTMORTEM.md).
