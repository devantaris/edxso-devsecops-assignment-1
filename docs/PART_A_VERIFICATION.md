# Part A Verification Story & Crash Proof

Here is what we tested step by step against the running Docker Compose stack (`http://localhost:8080`) to prove credits never get lost or double-charged, and that a broken frontend origin gets caught fast.

---

## Story 1: Credit Safety, Retries & Killing a Worker Mid-Job ([verify_part_a.py](../scripts/verify_part_a.py))

1. **Duplicate clicks & isolation (`Test A1`):**
   We sent the same `POST /api/generate` twice with the same `Idempotency-Key`. The second request returned `202` with `idempotent-replayed: true` and the exact same `job_id` - only **1** credit moved. Sending a changed payload with the same key returned `422`. When `bob` tried `GET /api/jobs/{alice_job_id}`, the API returned `404` so he couldn't even confirm Alice's job existed.
2. **Temporary glitches (`Test A2`):**
   We submitted a job told to fail twice (`simulate_fail_times: 2`). It failed twice, retried with backoff, and succeeded on attempt `3` with exactly **1** `'capture'` ledger entry.
3. **Permanent failure refund (`Test A3`):**
   We submitted a job told to fail `3` times. Once it hit max retries, the worker marked it `failed` and refunded the credit back to `available` (`'release'`).
4. **Pulling the plug mid-job (`Test A4` - `SIGKILL` recovery):**
   We started a 10-second job, waited until its status hit `running`, and ran `docker compose kill -s SIGKILL worker` mid-render, then started the workers back up. Here is the actual JSON log trail showing the same `request_id` from Edge all the way through recovery:
   ```json
   {"service": "edxso-studio-api", "message": "Video generation job queued", "request_id": "169c586ffbdd6c0155b58ebe3bd8f918", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_queued"}
   {"service": "edxso-studio-worker", "message": "Worker started video generation", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_started", "attempt": 1}
   {"service": "edxso-studio-reconciler", "message": "Requeued orphaned job from crashed worker", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "reconcile_requeue"}
   {"service": "edxso-studio-worker", "message": "Worker started video generation", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_started", "attempt": 2}
   {"service": "edxso-studio-worker", "message": "Video generation succeeded", "job_id": "f5326e61-5e6c-4293-9642-b31aad0d7f30", "event": "job_succeeded", "attempt": 2}
   ```
   We re-ran `verify_part_a.py` again after adding all Part B security hardening (`fc937ff` baseline) - all 4 tests passed cleanly with `end_reserved: 0` and `ledger_balanced: true`.

---

## Story 2: Catching the `localhost:8000` Bug Automatically ([verify_incident_alert.py](../scripts/verify_incident_alert.py))

To prove we wouldn't take 2+ hours like the Friday incident, we temporarily changed `frontend/config.js` to point at `http://localhost:8000/api` while everything else looked healthy.

- On the next 20s tick, the `probe` container spotted `localhost:8000` inside the live `/config.js` and flipped `studio_frontend_bad_origin` to `1`.
- Prometheus fired **`FrontendGenerateJourneyBroken` in `70.3 seconds`** (well inside the 5-minute goal).
- Restoring `/api` brought the alert back to normal right away.

**Screenshots:**
- Firing alert on Grafana: [grafana-dashboard-alert-firing.png](evidence/grafana-dashboard-alert-firing.png)
- Prometheus alert screen (`FIRING`): [prometheus-alerts-firing.png](evidence/prometheus-alerts-firing.png)
- Healthy recovered dashboard: [grafana-dashboard-healthy.png](evidence/grafana-dashboard-healthy.png)
