# Task 4 - 50-User k6 Load Test Story (Before & After)

All numbers below come directly from running [generate_load.js](../load-tests/k6/generate_load.js) via [run_load_test.py](../scripts/run_load_test.py) against our live Docker stack (`http://localhost:8080`). Nothing is extrapolated.

---

## Test setup

- **Machine:** Windows 11 (`Windows-11-10.0.26300-SP0`), `12` logical CPUs, `15.2 GB` RAM, Docker `29.7.2`
- **Load tool & commit:** `grafana/k6:0.55.0` at git commit `2bbd036` (before adding Part B single-IP edge rate limits)
- **Workload:** `50` simultaneous test users (`loadtest-01..50@fictional.edxso.demo`) log in, call `POST /api/generate` (`simulated_duration_sec: 30`), and poll `GET /api/jobs/{id}` every `3s` until all 50 jobs finish.

---

## Part 1 - Running it small first (`1 worker × 2 slots`) to see what breaks

Conventional guesses often worry about database locks or HTTP timeouts first. So I started deliberately small with **1 Celery worker holding 2 slots** (`2` videos rendering at a time) and hit it with all 50 users at once:

- **What did NOT break:** FastAPI accepted every single `POST /api/generate` cleanly (`0%` HTTP errors across `6,762` requests, `942.3 ms` p95 during the initial 50-user login/reserve burst).
- **What BROKE first:** The queue backed up immediately. With only `2` slots handling `50` concurrent 30s jobs, **all 50 piled into Redis**, the oldest job sat waiting **`732.29 seconds` (`12.2 min`)** - blowing past our `5-minute` SLA - and the whole batch took **`768.66s` (`12m 49s`)** to finish.

---

## Part 2 - Scaling the bottleneck (`4 workers × 4 slots = 16 slots`) and re-running

Next, I kept the exact same 50-user workload and scaled the worker pool from `2` slots up to `16` slots (`docker compose up -d --scale worker=4`, 4 concurrency each).

| Metric | Before (`2` slots) | After (`16` slots) | Improvement |
|---|---:|---:|---|
| Checks passed & HTTP errors | `150/150` · `0.00%` errs | `150/150` · `0.00%` errs | Clean under both |
| `POST /api/generate` p95 latency | `942.3 ms` | `940.4 ms` | API stayed steady |
| Peak Redis queue depth | `50` jobs waiting | `34` jobs waiting | `-32.0%` backlog |
| Oldest job wait time (SLA `< 300s`) | **`732.29 s` (`12.2m`)** | **`86.0 s` (`1.4m`)** | **`-88.3%`** (back inside SLA) |
| Total time to finish all 50 jobs | **`768.66 s` (`12m 49s`)** | **`125.09 s` (`2m 05s`)** | **`6.1×` faster** |
| Job completion speed | `0.0652 jobs/s` | `0.4057 jobs/s` | **`6.2×` throughput** |
| Reserved credits left / ledger mismatch | `0` / `0` | `0` / `0` | Zero leaked credits |

Visual proof of both runs side by side on Grafana: [grafana-dashboard-healthy.png](evidence/grafana-dashboard-healthy.png). Raw summaries live in [load-tests/results/](../load-tests/results/).

---

## Honest limits & real-world caveats

1. **`time.sleep(30)` scales cheaply; real FFmpeg/GPU wouldn't:** Simulated rendering adds almost zero CPU/GPU load, so `16` slots scaled cleanly on `12` logical CPUs. Real video rendering would saturate GPU VRAM and disk I/O unless run on dedicated GPU workers.
2. **Database connection limit:** Scaling beyond ~8 worker containers (`>32` processes) would mean raising Postgres `max_connections` or putting `PgBouncer` in front.
3. **Edge rate-limit note:** In Part B, we added single-IP Nginx rate limits (`10 req/s`). Running a single-machine `50`-user burst from `host.docker.internal` shares one IP, so controlled load tests either run inside the app network or temporarily relax the edge limit.
