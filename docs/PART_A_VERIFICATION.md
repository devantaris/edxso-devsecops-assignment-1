# Part A Verification & Crash Recovery Story

I verified credit safety, worker retries, mid-job `SIGKILL` recovery, and the 5-minute `localhost:8000` origin alert directly against the running Docker Compose stack (`http://localhost:8080`, Prometheus `:9090`, Grafana `:3000`).

---

## 1. Credit safety, retries, isolation, and killing a worker (`scripts/verify_part_a.py`)

I tested four cases sequentially in [verify_part_a.py](../scripts/verify_part_a.py):

1. **Duplicate clicks and cross-user isolation (Test A1):** I sent two identical `POST /api/generate` requests with the same `Idempotency-Key`. The second returned `202` with `idempotent-replayed: true` and the same `job_id` without reserving another credit. Reusing that key with a changed `product_name` returned `422`. When `bob` called `GET /api/jobs/{alice_job_id}`, the API returned `404` so he couldn't probe another user's job ID.
2. **Temporary failures (Test A2):** I submitted a job configured with `simulate_fail_times: 2` (`max_attempts=3`). It failed twice, backed off, and succeeded on attempt 3 with a single `'capture'` entry.
3. **Permanent failure refund (Test A3):** I submitted a job with `simulate_fail_times: 3`. After all 3 attempts failed, the worker marked it `failed` and released the reserved credit back to `available`.
4. **Pulling the plug mid-job (Test A4 - `SIGKILL` recovery):** I queued a 10-second job, waited until status reached `running`, ran `docker compose kill -s SIGKILL worker`, paused briefly, and restarted the workers. The reconciler saw the orphaned `running` job, re-queued it, and it finished `succeeded` on attempt 2.

Excerpt from `docker compose logs api worker reconciler` tracking one crashed job (`f5326e61-5e6c-4293-9642-b31aad0d7f30`) end to end via `request_id`:

```json
{"service": "edxso-studio-api", "message": "Video generation job queued", "request_id": "169c586ffbdd6c0155b58ebe3bd8f918", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_queued"}
{"service": "edxso-studio-worker", "message": "Worker started video generation", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_started", "attempt": 1}
{"service": "edxso-studio-reconciler", "message": "Requeued orphaned job from crashed worker", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "reconcile_requeue"}
{"service": "edxso-studio-worker", "message": "Worker started video generation", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_started", "attempt": 2}
{"service": "edxso-studio-worker", "message": "Video generation succeeded", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_succeeded", "attempt": 2}
```

One real regression showed up later during Part B: once I locked down `simulate_fail_times` behind `ALLOW_FAULT_INJECTION=false`, re-running `verify_part_a.py` as creator `alice` failed with `403`. Updating Tests A2 and A3 to authenticate as the seeded `admin` account fixed that, and re-running the full suite against the hardened images (`fastapi==0.170.4`, `PyJWT==2.15.1`) passed all 4 checks (`alice_start_available: 11 -> alice_end_available: 9`, `admin_start_available: 99 -> admin_end_available: 98`, `end_reserved: 0`, `ledger_balanced: true`).

---

## 2. Catching the `localhost:8000` incident automatically (`scripts/verify_incident_alert.py`)

To prove the monitoring catches the fictional Friday bug inside 5 minutes, I pointed `frontend/config.js` to `http://localhost:8000/api` while leaving the backend API completely healthy.

- On the next 20s cycle, `probe` detected `localhost:8000` in the live served bundle and set `studio_frontend_bad_origin = 1` and `studio_synthetic_probe_success = 0`.
- Prometheus transitioned `FrontendGenerateJourneyBroken` to `firing` in **70.3 seconds** (SLA target: under 5 minutes), and Grafana raised the active alert.
- Restoring `/api` returned the probe and dashboard to healthy.

Live evidence captures:
- Firing dashboard view: [grafana-dashboard-alert-firing.png](evidence/grafana-dashboard-alert-firing.png)
- Prometheus alert screen (`FIRING (1)`): [prometheus-alerts-firing.png](evidence/prometheus-alerts-firing.png)
- Healthy recovered dashboard: [grafana-dashboard-healthy.png](evidence/grafana-dashboard-healthy.png)

*Note: All test scenarios and thresholds were designed and executed by me; see [README.md](../README.md#ai-disclosure) for full AI tool disclosure.*
