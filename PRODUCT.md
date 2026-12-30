# Product

This is a small async AI video-ad studio and credit system built for the EDXSO DevSecOps & Product Security Intern assignment. All users (`@fictional.edxso.demo`) and 30-90s renders are synthetic test data.

## Surfaces

- **Creator Studio UI (`/` via Nginx `:8080`):** Plain HTML, CSS, and vanilla JS. Lets a logged-in creator check available vs reserved credits, submit a brief (`POST /api/generate`), watch job status poll live (`GET /api/jobs/{id}`), and verify the matching rows in `credit_ledger`.
- **Backend API (`/api/*`):** FastAPI handling JWT auth, idempotency locks, credit reservations, client error telemetry, and an admin overview route (`GET /api/admin/overview`).
- **Ops Dashboards (`Prometheus :9090`, `Grafana :3000`):** Live metrics and alerts for request rate, errors, latency, queue length, worker health, ledger invariant mismatches, and security probes.

## Core rules I wanted the product to hold

1. Never wait on a 1-5 minute render inside the HTTP request; return `202 Accepted` right away with a `job_id`.
2. Never lose or double-charge a credit. Reserve atomically, capture strictly once on completion, and release back on permanent failure or worker crash.
3. Keep fault injection (`simulate_fail_times`) and admin metrics off the creator studio UI and blocked behind admin checks in prod mode.
4. Keep `/config.js` relative (`/api`), avoid external CDNs, and never put secrets in frontend code.
