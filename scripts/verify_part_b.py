import concurrent.futures
import json
import re
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path


def load_env(path: str = ".env") -> dict[str, str]:
    env: dict[str, str] = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def http_req(method: str, url: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict, str]:
    req_headers = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read().decode("utf-8", errors="replace")


def psql_as_app(env: dict[str, str], sql_text: str, scalar: bool = False) -> tuple[int, str]:
    flags = ["-tAc"] if scalar else ["-c"]
    res = subprocess.run(
        [
            "docker", "compose", "exec", "-T",
            "-e", f"PGPASSWORD={env['APP_DB_PASSWORD']}",
            "postgres",
            "psql", "-U", env["APP_DB_USER"], "-d", env["POSTGRES_DB"], "-v", "ON_ERROR_STOP=1", *flags, sql_text,
        ],
        capture_output=True,
        text=True,
    )
    return res.returncode, (res.stdout + res.stderr).strip()


def main() -> None:
    env = load_env()
    base = "http://localhost:8080"
    pw = env["DEMO_USER_PASSWORD"]
    lines: list[str] = []

    def log(msg: str) -> None:
        print(msg)
        lines.append(msg)

    # Seed one low baseline invalid-token sample so Prometheus has the counter series
    # initialized before the burst in Step 4.
    http_req("GET", f"{base}/api/me", headers={"Authorization": "Bearer prime.invalid.token"})

    # 1. Database least privilege & RLS retest
    log("=== AFTER: Fix 1 - DB Least Privilege & Row Level Security ===")
    _, out_role = psql_as_app(
        env,
        "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;",
    )
    log(out_role)
    assert " f " in out_role and " t " not in out_role, out_role

    _, out_rls = psql_as_app(
        env,
        "SELECT tablename, rowsecurity FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename;",
    )
    log(out_rls)

    _, out_unset = psql_as_app(env, "SELECT count(*) AS jobs_visible_without_context FROM jobs;")
    log(out_unset)
    assert "\n   0\n" in out_unset or " 0\n" in out_unset or out_unset.splitlines()[-2].strip() == "0", out_unset

    _, alice_id = psql_as_app(
        env,
        "SELECT id FROM users WHERE email = 'alice@fictional.edxso.demo';",
        scalar=True,
    )
    _, bob_id = psql_as_app(
        env,
        "SELECT id FROM users WHERE email = 'bob@fictional.edxso.demo';",
        scalar=True,
    )
    _, out_alice = psql_as_app(
        env,
        f"BEGIN; SELECT set_config('app.current_user_id', '{alice_id}', true); "
        "SELECT count(*) AS alice_jobs_visible, "
        "count(DISTINCT user_id) AS distinct_users_visible_to_alice, "
        f"count(*) FILTER (WHERE user_id = '{bob_id}') AS bobs_jobs_visible_to_alice "
        "FROM jobs; COMMIT;",
    )
    log(out_alice)

    rc_del, out_del = psql_as_app(env, "DELETE FROM credit_ledger WHERE id = 1;")
    log(f"DELETE credit_ledger as edxso_app -> exit={rc_del} msg={out_del.splitlines()[0]}")
    assert rc_del != 0

    # 2. Edge hardening, WAF, dotfile block, CSP & controlled scraping test
    log("\n=== AFTER: Fix 2 - Edge WAF, Headers & Controlled Scraping ===")
    c_root, h_root, _ = http_req("GET", f"{base}/")
    log(f"GET / -> {c_root}")
    log(f"Content-Security-Policy -> {h_root.get('content-security-policy')}")
    log(f"X-Frame-Options -> {h_root.get('x-frame-options')}")
    assert h_root.get("content-security-policy"), "Missing CSP"

    c_env, _, _ = http_req("GET", f"{base}/.env")
    c_git, _, _ = http_req("GET", f"{base}/.git/config")
    c_sqli, _, _ = http_req("GET", f"{base}/api/health?id=1%20UNION%20SELECT%201")
    c_xss, _, _ = http_req("GET", f"{base}/api/health?q=<script>alert(1)</script>")
    c_ua, _, _ = http_req("GET", f"{base}/api/health", headers={"User-Agent": "sqlmap/1.7"})
    log(f"GET /.env -> {c_env} (expected 403)")
    log(f"GET /.git/config -> {c_git} (expected 403)")
    log(f"SQLi query probe -> {c_sqli} (expected 403)")
    log(f"XSS query probe -> {c_xss} (expected 403)")
    log(f"Scanner UA (sqlmap) -> {c_ua} (expected 403)")
    assert all(x == 403 for x in (c_env, c_git, c_sqli, c_xss, c_ua))

    # Controlled high-rate scraping burst against /api/jobs (unauthenticated) and /api/health
    def hit_health(_i: int) -> int:
        code, _, _ = http_req("GET", f"{base}/api/health")
        return code

    with concurrent.futures.ThreadPoolExecutor(max_workers=15) as pool:
        burst_codes = list(pool.map(hit_health, range(45)))
    ok_cnt = burst_codes.count(200)
    throttled_cnt = burst_codes.count(429)
    log(f"Controlled scraping burst (45 rapid requests): 200={ok_cnt}, 429_throttled={throttled_cnt}")
    assert throttled_cnt > 0, f"Expected 429 throttling, got {burst_codes}"

    # 3. Auth, RBAC, fault-injection gate & bundle audit
    log("\n=== AFTER: Fix 3 - RBAC, Object Isolation, Fault-Injection Gate & Bundle Audit ===")
    time.sleep(2)
    _, _, alice_login_raw = http_req("POST", f"{base}/api/auth/login", {"email": "alice@fictional.edxso.demo", "password": pw})
    alice_tok = json.loads(alice_login_raw)["access_token"]
    _, _, bob_login_raw = http_req("POST", f"{base}/api/auth/login", {"email": "bob@fictional.edxso.demo", "password": pw})
    bob_tok = json.loads(bob_login_raw)["access_token"]

    c_adm, _, _ = http_req("GET", f"{base}/api/admin/overview", headers={"Authorization": f"Bearer {alice_tok}"})
    log(f"Creator Alice -> GET /api/admin/overview -> {c_adm} (expected 403)")
    assert c_adm == 403

    c_fi, _, _ = http_req(
        "POST",
        f"{base}/api/generate",
        body={
            "product_name": "EDXSO Fault Injection Test",
            "target_audience": "K-12 Schools",
            "prompt": "Verify simulate_fail_times is blocked in production mode.",
            "simulate_fail_times": 2,
        },
        headers={"Authorization": f"Bearer {alice_tok}", "Idempotency-Key": f"sec-fi-{uuid.uuid4().hex[:8]}"},
    )
    log(f"Creator Alice -> simulate_fail_times=2 -> {c_fi} (expected 403)")
    assert c_fi == 403

    # Check Alice's own job list and verify Bob gets 404 for it
    _, _, jobs_raw = http_req("GET", f"{base}/api/jobs", headers={"Authorization": f"Bearer {alice_tok}"})
    alice_job_id = json.loads(jobs_raw)["jobs"][0]["job_id"]
    c_idor, _, _ = http_req("GET", f"{base}/api/jobs/{alice_job_id}", headers={"Authorization": f"Bearer {bob_tok}"})
    log(f"Bob -> GET /api/jobs/{alice_job_id} -> {c_idor} (expected 404)")
    assert c_idor == 404

    # Frontend bundle secret check
    bundle_parts = []
    for asset in ("/", "/config.js", "/app.js"):
        _, _, txt = http_req("GET", f"{base}{asset}")
        bundle_parts.append(txt)
    combined = "\n".join(bundle_parts)
    leaked = [pat for pat in (env["JWT_SECRET"], env["POSTGRES_PASSWORD"], env["APP_DB_PASSWORD"], env["DEMO_USER_PASSWORD"]) if pat and pat in combined]
    has_localhost = bool(re.search(r"https?://(?:localhost|127\.0\.0\.1)", combined, re.I))
    log(f"Frontend bundle audit -> leaked_secrets={len(leaked)} has_localhost={has_localhost}")
    assert len(leaked) == 0 and not has_localhost

    # 4. Trigger 2 Prometheus security alerts gently under Nginx rate limit (invalid Bearer tokens + 404 probes)
    log("\n=== AFTER: Triggering Security Alerts (RepeatedAuthFailures + EnumerationOrUnauthorizedProbeSpike) ===")
    time.sleep(16)  # Allow Prometheus to scrape baseline invalid_token counter before burst
    auth_401 = 0
    for _ in range(28):
        code, _, _ = http_req("GET", f"{base}/api/me", headers={"Authorization": "Bearer invalid.jwt.security.probe"})
        if code == 401:
            auth_401 += 1
        time.sleep(0.22)
    probe_404 = 0
    for _ in range(28):
        code, _, _ = http_req("GET", f"{base}/api/jobs/{uuid.uuid4()}", headers={"Authorization": f"Bearer {bob_tok}"})
        if code == 404:
            probe_404 += 1
        time.sleep(0.22)
    log(f"Security probe traffic sent -> invalid_token_401={auth_401}, enumeration_404={probe_404}")

    deadline = time.time() + 135
    firing_sec: list[str] = []
    while time.time() < deadline:
        _, _, raw_alerts = http_req("GET", "http://127.0.0.1:9090/api/v1/alerts")
        alerts = json.loads(raw_alerts).get("data", {}).get("alerts", [])
        firing_sec = sorted(
            a["labels"]["alertname"]
            for a in alerts
            if a.get("state") == "firing" and a["labels"].get("team") == "security"
        )
        if "RepeatedAuthFailures" in firing_sec and "EnumerationOrUnauthorizedProbeSpike" in firing_sec:
            break
        time.sleep(5)
    log(f"Firing security alerts observed in Prometheus: {firing_sec}")
    assert (
        "RepeatedAuthFailures" in firing_sec and "EnumerationOrUnauthorizedProbeSpike" in firing_sec
    ), f"Expected both security alerts firing, saw {firing_sec}"

    Path("docs/evidence/part_b_after.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\nSaved docs/evidence/part_b_after.txt successfully.")


if __name__ == "__main__":
    main()
