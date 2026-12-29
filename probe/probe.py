import json
import logging
import os
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urljoin

import httpx
from prometheus_client import Gauge, start_http_server


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "level": record.levelname,
                "service": "edxso-synthetic-probe",
                "message": record.getMessage(),
            }
        )


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])
logger = logging.getLogger("edxso.probe")

PROBE_SUCCESS = Gauge("studio_synthetic_probe_success", "1 if synthetic frontend+generate journey passed, else 0")
BAD_ORIGIN = Gauge("studio_frontend_bad_origin", "1 if live served frontend references localhost/127.0.0.1 API URL")
LAST_SUCCESS_TS = Gauge("studio_synthetic_last_success_timestamp_seconds", "Unix timestamp of last passing synthetic probe")
PROBE_LATENCY = Gauge("studio_synthetic_probe_duration_seconds", "Duration of last synthetic probe cycle")

LOCALHOST_API_RE = re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?(?:/api\b)?", re.IGNORECASE)
API_CONFIG_RE = re.compile(r"""apiBaseUrl\s*[:=]\s*["']([^"']+)["']""")
SCRIPT_SRC_RE = re.compile(r"""<script[^>]+src=["']([^"']+)["']""", re.IGNORECASE)

EDGE_URL = os.environ.get("EDGE_URL", "http://edge").rstrip("/") + "/"
PROBE_EMAIL = os.environ["SYNTHETIC_PROBE_EMAIL"]
PROBE_PASSWORD = os.environ["SYNTHETIC_PROBE_PASSWORD"]
PROBE_INTERVAL = int(os.environ.get("PROBE_INTERVAL_SEC", "20"))
GENERATE_EVERY_N = int(os.environ.get("PROBE_GENERATE_EVERY_N", "3"))


def resolve_frontend_api_base(client: httpx.Client) -> tuple[str, bool]:
    """
    Fetch the live frontend HTML and referenced JS assets from the edge proxy,
    extract the configured API base URL, and detect accidental localhost/127.0.0.1 references.
    """
    resp = client.get(EDGE_URL)
    resp.raise_for_status()
    html = resp.text

    bundles = [html]
    for src in SCRIPT_SRC_RE.findall(html):
        asset_url = urljoin(EDGE_URL, src)
        asset_resp = client.get(asset_url)
        asset_resp.raise_for_status()
        bundles.append(asset_resp.text)

    combined = "\n".join(bundles)
    bad_origin = bool(LOCALHOST_API_RE.search(combined))

    match = API_CONFIG_RE.search(combined)
    configured_base = match.group(1).strip() if match else "/api"
    return configured_base, bad_origin


def run_probe_cycle(client: httpx.Client, run_generate: bool) -> None:
    started = time.perf_counter()
    try:
        api_base, bad_origin = resolve_frontend_api_base(client)
        BAD_ORIGIN.set(1 if bad_origin else 0)
        if bad_origin:
            raise RuntimeError(f"Frontend bundle contains disallowed localhost origin (apiBaseUrl={api_base})")

        api_root = urljoin(EDGE_URL, api_base.lstrip("/") if not api_base.startswith("http") else api_base).rstrip("/")
        if api_base.startswith("/"):
            api_root = EDGE_URL.rstrip("/") + api_base.rstrip("/")

        health = client.get(f"{api_root}/health")
        health.raise_for_status()

        login_resp = client.post(
            f"{api_root}/auth/login",
            json={"email": PROBE_EMAIL, "password": PROBE_PASSWORD},
        )
        login_resp.raise_for_status()
        token = login_resp.json()["access_token"]

        if run_generate:
            minute_bucket = int(time.time() // 60)
            gen_resp = client.post(
                f"{api_root}/generate",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Idempotency-Key": f"synthetic-probe-{minute_bucket}",
                },
                json={
                    "product_name": "EDXSO Synthetic Probe Check",
                    "target_audience": "Automated Health Verification",
                    "prompt": "Synthetic end-to-end verification of async job submission and credit reserve.",
                    "simulated_duration_sec": 30,
                    "simulate_fail_times": 0,
                },
            )
            gen_resp.raise_for_status()
            job_id = gen_resp.json()["job_id"]
            status_resp = client.get(
                f"{api_root}/jobs/{job_id}",
                headers={"Authorization": f"Bearer {token}"},
            )
            status_resp.raise_for_status()

        PROBE_SUCCESS.set(1)
        LAST_SUCCESS_TS.set(time.time())
        logger.info("Synthetic probe succeeded (api_base=%s, generate=%s)", api_base, run_generate)
    except Exception as exc:
        PROBE_SUCCESS.set(0)
        logger.error("Synthetic probe failed: %s", exc)
    finally:
        PROBE_LATENCY.set(time.perf_counter() - started)


def main() -> None:
    start_http_server(9102)
    logger.info("Synthetic probe started on :9102 targeting %s", EDGE_URL)
    cycle = 0
    with httpx.Client(timeout=8.0) as client:
        while True:
            run_probe_cycle(client, run_generate=(cycle % GENERATE_EVERY_N == 0))
            cycle += 1
            time.sleep(PROBE_INTERVAL)


if __name__ == "__main__":
    main()
