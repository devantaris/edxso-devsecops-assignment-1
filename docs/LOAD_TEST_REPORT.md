# Task 4 - 50-User Concurrent Load Test Report (Before & After)

All measurements below were collected directly against the running Docker Compose stack (`http://localhost:8080`) using [generate_load.js](../load-tests/k6/generate_load.js) and [run_load_test.py](../scripts/run_load_test.py). Nothing is estimated or extrapolated.

---

## Test environment and script

- Host OS: Windows 11 (`Windows-11-10.0.26300-SP0`)
- Hardware: `12` logical CPUs, `15.2 GB` RAM
- Docker Engine: `29.7.2`
- Load tool: `grafana/k6:0.55.0` hitting `http://host.docker.internal:8080` at git commit `2bbd036` (prior to Part B single-IP edge rate limits)
- Workload: `50` virtual users authenticating concurrently (`loadtest-01..50@fictional.edxso.demo`), sending `POST /api/generate` (`simulated_duration_sec: 30`), and polling `GET /api/jobs/{id}` every `3s` until all 50 complete.

---

## Part 1 - Starting small (`1 worker x 2 slots`) to see what breaks first

Instead of scaling workers blindly, I ran the 50-user burst with just 1 Celery worker at concurrency 2 (`2` active render slots) to observe the first real bottleneck:

- What did NOT break: FastAPI accepted all 50 concurrent logins and `POST /api/generate` calls with `0.00%` HTTP errors (`0 / 6,762` across the run, `793.2 ms` avg / `942.3 ms` p95 on `POST /api/generate`). Postgres transaction locking never threw an error.
- What BROKE first: Queue saturation and wait latency. With only `2` worker slots draining `50` concurrent 30s jobs, `peak_redis_queue_length` hit `50`, oldest queued job age peaked at **732.29 seconds (12.2 minutes)** - violating the 300s `WorkerQueueStalled` threshold - and total drain took **768.66s (12m 49s)**.

---

## Part 2 - Scaling to `4 workers x 4 slots = 16 slots` and re-testing

Keeping FastAPI (`max_size=20` DB pool) and the 50-user `k6` script unchanged, I scaled the worker pool to `4` containers x `4` concurrency (`docker compose up -d --scale worker=4`) and re-ran the test.

| Metric | Before (`1 worker x 2`) | After (`4 workers x 4`) | Change |
|---|---:|---:|---|
| Checks passed (`login`, `202`, `job_id`) | `150 / 150` (`100%`) | `150 / 150` (`100%`) | 0 failures |
| HTTP failure rate (`http_req_failed`) | `0.00%` (`0 / 6,762`) | `0.00%` (`0 / 1,149`) | 0 errors |
| `POST /api/generate` latency (avg / p95) | `793.2 ms` / `942.3 ms` | `712.2 ms` / `940.4 ms` | Steady API |
| Overall `http_req_duration` (avg / p95) | `32.1 ms` / `39.1 ms` | `100.4 ms` / `838.2 ms` | Fewer poll requests |
| Job throughput | `0.0652 jobs/s` | `0.4057 jobs/s` | **6.2x faster** |
| Peak queue depth (Redis / DB) | `50` / `50` | `34` / `34` | -32.0% backlog |
| Peak oldest queued job age | `732.29 s` (`12.2 min`) | `86.0 s` (`1.4 min`) | **-88.3%** (under 300s SLA) |
| Average / Max job E2E duration | `403.0 s` / `764.9 s` | `64.1 s` / `121.7 s` | **6.3x faster** |
| Total drain time | `768.66 s` (`12m 49s`) | `125.09 s` (`2m 05s`) | **6.1x faster** |
| Post-run reserved credits / ledger mismatch | `0` / `0` | `0` / `0` | Zero leaked holds |

Grafana comparison of both runs is in [grafana-dashboard-healthy.png](evidence/grafana-dashboard-healthy.png), and raw JSON summaries are saved in [before-summary.json](../load-tests/results/before-summary.json), [before-meta.json](../load-tests/results/before-meta.json), [after-summary.json](../load-tests/results/after-summary.json), and [after-meta.json](../load-tests/results/after-meta.json).

---

## Honest limitations and notes

1. **`time.sleep(30)` vs real GPU rendering:** Simulated I/O sleeps scaled cleanly from 2 to 16 slots on 12 logical CPUs. Real FFmpeg or diffusion rendering would hit GPU VRAM, CPU, or disk I/O ceilings much sooner and require dedicated GPU worker queues.
2. **Why overall `http_req_duration` p95 rose (`39.1 ms -> 838.2 ms`):** Faster job draining cut `GET /api/jobs/{id}` polling requests by `83.0%` (`6,762 -> 1,149`), so the initial 50-user `POST /api/auth/login` (PBKDF2-SHA256) + `POST /api/generate` burst made up a much larger share of total requests.
3. **Database connections at higher scale:** Scaling past ~8 worker containers (`> 32` worker processes) would mean raising Postgres `max_connections` or putting `PgBouncer` in front.
4. **Part B edge rate-limit note:** In Part B, I added single-IP Nginx rate limits (`10 req/s` on `/api/`). Running a 50-VU single-machine `k6` burst from `host.docker.internal` shares one IP, so repeat load runs would either target internal service networking or relax the rate limit for the test window.

*Note: Load methodology, bottleneck tuning, and measurements were planned and run by me; see [README.md](../README.md#ai-disclosure) for full AI tool disclosure.*
