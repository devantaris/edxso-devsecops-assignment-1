# Part A Verification & Live Evidence

All checks below were executed directly against the running Docker Compose stack (`http://localhost:8080`, Prometheus `127.0.0.1:9090`, Grafana `127.0.0.1:3000`).

---

## 1. Credit Safety, Retries, Object Isolation & Worker Crash Recovery (`scripts/verify_part_a.py`)

| Test Case | What Was Tested | Measured Outcome |
|---|---|---|
| **A1. Idempotency & Isolation** | Duplicate `POST /api/generate` with identical `Idempotency-Key`, conflicting payload with same key, cross-user `GET /api/jobs/{id}` | Duplicate returned `202` + `idempotent-replayed: true` with same `job_id`; conflict returned `422`; Bob accessing Alice's job returned `404` |
| **A2. Transient Retries** | `simulate_fail_times: 2` (`max_attempts=3`) | Failed twice, retried with backoff, succeeded on `attempt 3` with exactly **1** `capture` entry |
| **A3. Permanent Failure Refund** | `simulate_fail_times: 3` (`max_attempts=3`) | Reached `status = failed`, released reserved credit back to `available` via single `release` ledger entry |
| **A4. Mid-Job Worker `SIGKILL`** | `docker compose kill -s SIGKILL worker` while job `f5326e61-5e6c-4293-9642-b31aad0d7f30` was `running`, followed by `docker compose start worker` | `reconciler` detected orphaned job and requeued it (`reconcile_requeue`); job completed `succeeded` on `attempt 2` with `reserved = 0` and `ledger_balanced = true` |

### End-to-End Structured Log Trace (`request_id` + `job_id`)

Sample excerpt captured from `docker compose logs api worker reconciler` during Test A4:

```json
{"timestamp": "2026-12-29T13:56:05.452005+00:00", "level": "INFO", "service": "edxso-studio-api", "message": "Video generation job queued", "request_id": "169c586ffbdd6c0155b58ebe3bd8f918", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_queued"}
{"timestamp": "2026-12-29T13:56:05.456638+00:00", "level": "INFO", "service": "edxso-studio-worker", "message": "Worker started video generation", "request_id": "169c586ffbdd6c0155b58ebe3bd8f918", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_started", "duration_ms": 10000, "attempt": 1}
{"timestamp": "2026-12-29T13:56:45.733019+00:00", "level": "WARNING", "service": "edxso-studio-reconciler", "message": "Requeued orphaned job from crashed worker", "request_id": null, "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "reconcile_requeue"}
{"timestamp": "2026-12-29T13:56:45.820043+00:00", "level": "INFO", "service": "edxso-studio-worker", "message": "Worker started video generation", "request_id": "169c586ffbdd6c0155b58ebe3bd8f918", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_started", "duration_ms": 10000, "attempt": 2}
{"timestamp": "2026-12-29T13:56:55.845644+00:00", "level": "INFO", "service": "edxso-studio-worker", "message": "Video generation succeeded", "request_id": "169c586ffbdd6c0155b58ebe3bd8f918", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_succeeded", "attempt": 2}
```

---

## 2. Detecting the Fictional `localhost:8000` Incident Within 5 Minutes (`scripts/verify_incident_alert.py`)

- **Test method:** Replaced `frontend/config.js` with `apiBaseUrl: "http://localhost:8000/api"` while the stack remained live.
- **Measured detection:** `probe` flagged `studio_frontend_bad_origin = 1` and `studio_synthetic_probe_success = 0` on the next 20s cycle; Prometheus `FrontendGenerateJourneyBroken` transitioned to **`firing` in 70.3 seconds** (SLA: `< 300s`), and Grafana Unified Alerting raised `Generate Journey Broken (Frontend / Origin Check)`.
- **Visual evidence:**
  - Firing alert & Grafana dashboard: [grafana-dashboard-alert-firing.png](evidence/grafana-dashboard-alert-firing.png)
  - Prometheus alerts UI (`FIRING (1)`): [prometheus-alerts-firing.png](evidence/prometheus-alerts-firing.png)
  - Recovered healthy dashboard: [grafana-dashboard-healthy.png](evidence/grafana-dashboard-healthy.png)
