import argparse
import json
import os
import platform
import subprocess
import threading
import time
import urllib.request
from pathlib import Path


def load_env(path: str = ".env") -> dict[str, str]:
    env: dict[str, str] = {}
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def prom_scalar(query: str) -> float:
    url = f"http://127.0.0.1:9090/api/v1/query?query={query}"
    with urllib.request.urlopen(url, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    res = data.get("data", {}).get("result", [])
    return float(res[0]["value"][1]) if res else 0.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True, choices=["before", "after"])
    parser.add_argument("--sim-duration", type=int, default=30)
    args = parser.parse_args()

    env = load_env()
    pw = env["DEMO_USER_PASSWORD"]
    repo_root = Path.cwd().resolve()
    results_dir = repo_root / "load-tests" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    run_id = f"{args.label}-{int(time.time())}"
    stop_event = threading.Event()
    samples: list[dict] = []

    def sample_loop() -> None:
        while not stop_event.is_set():
            try:
                samples.append({
                    "ts": round(time.time(), 1),
                    "queue_length": prom_scalar("studio_queue_length"),
                    "oldest_age_s": prom_scalar("studio_oldest_queued_job_age_seconds"),
                    "live_workers": prom_scalar("studio_live_workers"),
                    "running_jobs": prom_scalar('studio_jobs_status_count{status="running"}'),
                    "queued_jobs": prom_scalar('studio_jobs_status_count{status="queued"}'),
                })
            except Exception:
                pass
            stop_event.wait(5.0)

    sampler = threading.Thread(target=sample_loop, daemon=True)
    sampler.start()

    started = time.time()
    cmd = [
        "docker", "run", "--rm",
        "--add-host=host.docker.internal:host-gateway",
        "-v", f"{repo_root / 'load-tests' / 'k6'}:/scripts:ro",
        "-v", f"{results_dir}:/results",
        "-e", f"DEMO_USER_PASSWORD={pw}",
        "-e", f"SIM_DURATION_SEC={args.sim_duration}",
        "-e", f"TEST_RUN_ID={run_id}",
        "-e", "BASE_URL=http://host.docker.internal:8080",
        "grafana/k6:0.55.0",
        "run", "--summary-export", f"/results/{args.label}-summary.json",
        "/scripts/generate_load.js",
    ]
    proc = subprocess.run(cmd, check=False)
    elapsed_sec = round(time.time() - started, 2)
    stop_event.set()
    sampler.join(timeout=3)

    peak_queue = max((s["queue_length"] for s in samples), default=0.0)
    peak_queued_db = max((s["queued_jobs"] for s in samples), default=0.0)
    peak_oldest_s = max((s["oldest_age_s"] for s in samples), default=0.0)
    sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    docker_ver = subprocess.check_output(["docker", "version", "--format", "{{.Server.Version}}"], text=True).strip()

    # Check post-test ledger invariant via Postgres directly inside Compose network
    inv_sql = (
        "SELECT count(*) FROM accounts a "
        "LEFT JOIN credit_ledger l ON l.user_id = a.user_id "
        "GROUP BY a.user_id, a.reserved "
        "HAVING a.reserved <> COALESCE(sum(CASE WHEN l.entry_type='reserve' THEN l.amount "
        "WHEN l.entry_type IN ('capture','release') THEN -l.amount ELSE 0 END), 0);"
    )
    inv_out = subprocess.check_output(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", env["POSTGRES_USER"], "-d", env["POSTGRES_DB"], "-tAc", inv_sql],
        text=True,
    ).strip()

    res_out = subprocess.check_output(
        ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", env["POSTGRES_USER"], "-d", env["POSTGRES_DB"], "-tAc",
         "SELECT COALESCE(sum(a.reserved), 0) FROM accounts a JOIN users u ON u.id = a.user_id WHERE u.email LIKE 'loadtest-%';"],
        text=True,
    ).strip()

    meta = {
        "label": args.label,
        "run_id": run_id,
        "exit_code": proc.returncode,
        "total_drain_sec": elapsed_sec,
        "sim_duration_sec": args.sim_duration,
        "peak_redis_queue_length": peak_queue,
        "peak_db_queued_jobs": peak_queued_db,
        "peak_oldest_queued_age_sec": round(peak_oldest_s, 2),
        "ledger_mismatched_accounts": len([line for line in inv_out.splitlines() if line.strip()]),
        "total_reserved_after": int(res_out or 0),
        "environment": {
            "os": platform.platform(),
            "cpu_count": os.cpu_count(),
            "docker_server_version": docker_ver,
            "git_sha": sha,
        },
        "samples": samples,
    }
    (results_dir / f"{args.label}-meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in meta.items() if k != "samples"}, indent=2))
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


if __name__ == "__main__":
    main()
