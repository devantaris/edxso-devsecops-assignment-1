import json
import subprocess
import time
import urllib.error
import urllib.request
import uuid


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


def http_json(method: str, url: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, dict, dict]:
    req_headers = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        return err.code, {k.lower(): v for k, v in err.headers.items()}, json.loads(raw) if raw else {}


def login(base: str, email: str, password: str) -> str:
    code, _, data = http_json("POST", f"{base}/api/auth/login", {"email": email, "password": password})
    assert code == 200, (code, data)
    return data["access_token"]


def wait_for_terminal(base: str, token: str, job_id: str, timeout_sec: int = 120) -> dict:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        code, _, data = http_json(
            "GET",
            f"{base}/api/jobs/{job_id}",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert code == 200, (code, data)
        if data["status"] in ("succeeded", "failed"):
            return data
        time.sleep(2)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout_sec}s")


def main() -> None:
    env = load_env()
    base = "http://localhost:8080"
    pw = env["DEMO_USER_PASSWORD"]

    alice_tok = login(base, "alice@fictional.edxso.demo", pw)
    bob_tok = login(base, "bob@fictional.edxso.demo", pw)
    admin_tok = login(base, "admin@fictional.edxso.demo", pw)

    _, _, me0 = http_json("GET", f"{base}/api/me", headers={"Authorization": f"Bearer {alice_tok}"})
    start_avail = me0["credits"]["available"]
    _, _, adm0 = http_json("GET", f"{base}/api/me", headers={"Authorization": f"Bearer {admin_tok}"})
    admin_start_avail = adm0["credits"]["available"]

    # 1. Idempotency replay, 422 payload conflict, and 404 cross-user isolation
    key1 = f"verify-idem-{uuid.uuid4().hex[:8]}"
    body1 = {
        "product_name": "EDXSO Verification Study",
        "target_audience": "K-12 School Leaders",
        "prompt": "Automated verification of idempotent reserve and object-level isolation.",
        "simulated_duration_sec": 3,
        "simulate_fail_times": 0,
    }
    c1, _, j1 = http_json(
        "POST",
        f"{base}/api/generate",
        body=body1,
        headers={"Authorization": f"Bearer {alice_tok}", "Idempotency-Key": key1},
    )
    assert c1 == 202 and j1["replayed"] is False, (c1, j1)

    c2, h2, j2 = http_json(
        "POST",
        f"{base}/api/generate",
        body=body1,
        headers={"Authorization": f"Bearer {alice_tok}", "Idempotency-Key": key1},
    )
    assert c2 == 202 and h2.get("idempotent-replayed") == "true" and j2["job_id"] == j1["job_id"], (c2, h2, j2)

    c_conf, _, _ = http_json(
        "POST",
        f"{base}/api/generate",
        body={**body1, "product_name": "Tampered Payload"},
        headers={"Authorization": f"Bearer {alice_tok}", "Idempotency-Key": key1},
    )
    assert c_conf == 422, f"Expected 422, got {c_conf}"

    c_bob, _, _ = http_json("GET", f"{base}/api/jobs/{j1['job_id']}", headers={"Authorization": f"Bearer {bob_tok}"})
    assert c_bob == 404, f"Expected 404 for Bob accessing Alice's job, got {c_bob}"

    done1 = wait_for_terminal(base, alice_tok, j1["job_id"])
    assert done1["status"] == "succeeded", done1
    print(f"[PASS] Test A1 (Idempotency + 422 + 404 isolation): job={j1['job_id']}")

    # 2. Transient retry recovery (fails 2x, succeeds on 3rd attempt -> single capture, admin role bypasses prod fault gate)
    key2 = f"verify-retry-{uuid.uuid4().hex[:8]}"
    c_ret, _, j_ret = http_json(
        "POST",
        f"{base}/api/generate",
        body={
            "product_name": "EDXSO Retry Safety Test",
            "target_audience": "K-12 Principals",
            "prompt": "Verify transient failures retry cleanly without double-charging.",
            "simulated_duration_sec": 2,
            "simulate_fail_times": 2,
        },
        headers={"Authorization": f"Bearer {admin_tok}", "Idempotency-Key": key2},
    )
    assert c_ret == 202, (c_ret, j_ret)
    done2 = wait_for_terminal(base, admin_tok, j_ret["job_id"], timeout_sec=60)
    assert done2["status"] == "succeeded" and done2["attempts"] == 3, done2
    print(f"[PASS] Test A2 (Retries without double charge): job={j_ret['job_id']} attempts={done2['attempts']}")

    # 3. Terminal failure refund (exhausts 3 attempts -> credit released, admin role)
    key3 = f"verify-refund-{uuid.uuid4().hex[:8]}"
    c_fail, _, j_fail = http_json(
        "POST",
        f"{base}/api/generate",
        body={
            "product_name": "EDXSO Refund Reconciliation Test",
            "target_audience": "School Trustees",
            "prompt": "Verify permanent worker failure releases reserved credit cleanly.",
            "simulated_duration_sec": 1,
            "simulate_fail_times": 3,
        },
        headers={"Authorization": f"Bearer {admin_tok}", "Idempotency-Key": key3},
    )
    assert c_fail == 202, (c_fail, j_fail)
    done3 = wait_for_terminal(base, admin_tok, j_fail["job_id"], timeout_sec=60)
    assert done3["status"] == "failed" and done3["attempts"] == 3, done3
    print(f"[PASS] Test A3 (Permanent failure refund): job={j_fail['job_id']} error={done3['error_message']}")

    # 4. Kill worker mid-job (SIGKILL) and verify recovery with single charge
    key4 = f"verify-crash-{uuid.uuid4().hex[:8]}"
    c_cr, _, j_cr = http_json(
        "POST",
        f"{base}/api/generate",
        body={
            "product_name": "EDXSO Mid-Job Crash Recovery",
            "target_audience": "K-12 School Leaders",
            "prompt": "Simulate SIGKILL mid-render and prove single-charge recovery.",
            "simulated_duration_sec": 10,
            "simulate_fail_times": 0,
        },
        headers={"Authorization": f"Bearer {alice_tok}", "Idempotency-Key": key4},
    )
    assert c_cr == 202, (c_cr, j_cr)
    jid4 = j_cr["job_id"]

    deadline = time.time() + 30
    while time.time() < deadline:
        _, _, st = http_json("GET", f"{base}/api/jobs/{jid4}", headers={"Authorization": f"Bearer {alice_tok}"})
        if st["status"] == "running":
            break
        time.sleep(1)
    else:
        raise TimeoutError("Job did not enter running state before SIGKILL test")

    subprocess.run(["docker", "compose", "kill", "-s", "SIGKILL", "worker"], check=True)
    print(f"[INFO] Sent SIGKILL to worker while job {jid4} was running")
    time.sleep(3)
    subprocess.run(["docker", "compose", "start", "worker"], check=True)

    done4 = wait_for_terminal(base, alice_tok, jid4, timeout_sec=120)
    assert done4["status"] == "succeeded", done4
    print(f"[PASS] Test A4 (SIGKILL worker recovery): job={jid4} status={done4['status']} attempts={done4['attempts']}")

    _, _, me_end = http_json("GET", f"{base}/api/me", headers={"Authorization": f"Bearer {alice_tok}"})
    expected_avail = start_avail - 2
    assert me_end["credits"]["available"] == expected_avail, (me_end["credits"], expected_avail)
    assert me_end["credits"]["reserved"] == 0, me_end["credits"]

    _, _, adm_end = http_json("GET", f"{base}/api/me", headers={"Authorization": f"Bearer {admin_tok}"})
    assert adm_end["credits"]["available"] == admin_start_avail - 1, (adm_end["credits"], admin_start_avail - 1)
    assert adm_end["credits"]["reserved"] == 0, adm_end["credits"]

    c_adm, _, admin_ov = http_json("GET", f"{base}/api/admin/overview", headers={"Authorization": f"Bearer {admin_tok}"})
    assert c_adm == 200 and admin_ov["ledger_balanced"] is True, (c_adm, admin_ov)
    print(json.dumps({
        "alice_start_available": start_avail,
        "alice_end_available": me_end["credits"]["available"],
        "admin_start_available": admin_start_avail,
        "admin_end_available": adm_end["credits"]["available"],
        "end_reserved": me_end["credits"]["reserved"],
        "ledger_balanced": admin_ov["ledger_balanced"],
        "job_counts": admin_ov["job_counts"],
    }, indent=2))


if __name__ == "__main__":
    main()
