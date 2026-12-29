# Task 4 — 50-User Concurrent Load Test Report (Before & After)

All measurements below were collected directly by running [generate_load.js](../load-tests/k6/generate_load.js) via [run_load_test.py](../scripts/run_load_test.py) against the live Docker Compose stack (`http://localhost:8080`), with zero unmeasured or extrapolated results.

---

## 1. Test Environment & Script

- **Host OS:** Windows 11 (`Windows-11-10.0.26300-SP0`)
- **CPU / RAM:** `12` logical CPUs, `15.2 GB` host RAM
- **Container Engine:** Docker `29.7.2`
- **Load Generator:** `grafana/k6:0.55.0` running on host bridge (`http://host.docker.internal:8080`)
- **Git Commit:** `2bbd036` (before scaling `worker` concurrency from `2` to `4` in `docker-compose.yml`)
- **Workload:** `50` virtual users concurrently authenticating as 50 seeded accounts (`loadtest-01..50@fictional.edxso.demo`), sending `POST /api/generate` (`simulated_duration_sec: 30`), and polling `GET /api/jobs/{id}` every `3s` until completion.

---

## 2. What Broke First (Baseline Bottleneck Diagnosis)

In the **Before** baseline (`1` Celery worker container × `--concurrency=2` = **2 parallel execution slots**):
- **The HTTP API tier did NOT fail:** `POST /api/generate` returned `202 Accepted` for all 50 concurrent requests with `0.00%` HTTP errors (`942.3 ms` p95 under the simultaneous 50-user login + reserve burst).
- **What broke first was queue saturation and job wait time:** With only `2` worker slots draining `50` simultaneous `30s` jobs, all `50` queued immediately (`peak_redis_queue_length = 50`), **oldest queued job age climbed to `732.29 seconds` (12.2 minutes)**—breaching our `300s` (`5m`) `WorkerQueueStalled` SLA—and users waited an average of **`403.0s` (`6m 43s`)** (`768.66s` total drain).

### Change Applied
Scaled the worker pool from **2 execution slots** (`1 worker × concurrency=2`) to **16 execution slots** (`4 workers × --concurrency=4` via `docker compose up -d --scale worker=4`) while preserving single-process FastAPI metrics accuracy and bounded PostgreSQL pooling (`max_size=20`).

---

## 3. Measured Before vs. After Results

| Metric | Before (`1 worker × 2 slots`) | After (`4 workers × 4 slots`) | Delta |
|---|---:|---:|---|
| Virtual Users / Iterations | `50` / `50` | `50` / `50` | Identical workload |
| Checks Passed (`login`, `202`, `job_id`) | `150 / 150` (`100%`) | `150 / 150` (`100%`) | `0` failures |
| HTTP Error Rate (`http_req_failed`) | `0.00%` (`0 / 6,762`) | `0.00%` (`0 / 1,149`) | `0` errors |
| `POST /api/generate` Latency (avg / p95) | `793.2 ms` / `942.3 ms` | `712.2 ms` / `940.4 ms` | `-10.2%` avg, steady p95 |
| Overall HTTP `http_req_duration` (avg / p95) | `32.1 ms` / `39.1 ms` | `100.4 ms` / `838.2 ms` | Higher burst share vs long poll |
| Total HTTP Requests (incl. 3s polling) | `6,762` (`8.82 req/s`) | `1,149` (`9.32 req/s`) | `83.0%` fewer poll calls |
| Job Completion Throughput | `0.0652 jobs/s` | `0.4057 jobs/s` | **6.2× faster** |
| Peak Queue Depth (Redis / DB) | `50` / `50` | `34` / `34` | `-32.0%` backlog |
| Peak Oldest Queued Job Age | `732.29 s` (`12.2 min`) | `86.0 s` (`1.4 min`) | **-88.3%** (stays under 300s SLA) |
| Average Job End-to-End Duration | `403.0 s` (`6m 43s`) | `64.1 s` (`1m 04s`) | **6.3× faster** |
| Max Job End-to-End Duration | `764.9 s` (`12m 45s`) | `121.7 s` (`2m 02s`) | **6.3× faster** |
| Total Suite Drain Time | `768.66 s` (`12m 49s`) | `125.09 s` (`2m 05s`) | **6.1× faster** |
| Post-Test `loadtest-%` Reserved Credits | `0` | `0` | Zero leaked holds |
| Ledger Invariant Mismatches (`credit_ledger`) | `0` | `0` | `133 reserves = 132 captures + 1 release` |

Raw outputs archived in [before-summary.json](../load-tests/results/before-summary.json), [before-meta.json](../load-tests/results/before-meta.json), [after-summary.json](../load-tests/results/after-summary.json), and [after-meta.json](../load-tests/results/after-meta.json). Visual Grafana comparison of both runs is visible in [grafana-dashboard-healthy.png](evidence/grafana-dashboard-healthy.png).

---

## 4. Honest Limitations & Production Notes

- **Simulated I/O sleep vs. real video rendering:** Because workers simulate rendering with `time.sleep(30)`, horizontal scaling from 2 to 16 slots gave near-linear ~6.1× speedup on 12 logical CPUs. Real GPU/FFmpeg video rendering would saturate GPU VRAM, CPU, or disk I/O much earlier unless queued onto dedicated GPU worker nodes.
- **Polling overhead & initial burst:** In `After`, `http_req_duration` p95 increased (`39ms → 838ms`) solely because fewer total `GET /api/jobs/{id}` polls ran (`1,149` vs `6,762`), making the initial 50-user `POST /api/auth/login` (PBKDF2-SHA256) + `POST /api/generate` burst represent a larger fraction of all HTTP calls.
- **Database connection ceiling:** Scaling beyond ~8 worker containers (`>32` Celery processes) would require raising Postgres `max_connections` or placing PgBouncer in front of PostgreSQL.
- **Part B edge rate limiting note:** Single-IP host load tests from Docker (`host.docker.internal`) share one client IP; Part B edge rate limits will need an explicit documented bypass/allowance for controlled load tests.
