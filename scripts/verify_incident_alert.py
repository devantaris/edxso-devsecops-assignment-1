import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

CONFIG_PATH = Path("frontend/config.js")

GOOD_CONFIG = """// Runtime public configuration for EDXSO AI Content Studio.
// API base path must remain relative (`/api`) so deployments work behind any edge origin.
window.EDXSO_CONFIG = {
  apiBaseUrl: "/api",
  environmentLabel: "Fictional Assessment Demo",
};
"""

BROKEN_CONFIG = """// Simulated Friday incident: frontend accidentally points to localhost:8000
window.EDXSO_CONFIG = {
  apiBaseUrl: "http://localhost:8000/api",
  environmentLabel: "Fictional Assessment Demo (Incident Simulation)",
};
"""


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def trigger_incident() -> None:
    started = time.time()
    CONFIG_PATH.write_text(BROKEN_CONFIG, encoding="utf-8")
    print("[INFO] Deployed simulated broken frontend config pointing to http://localhost:8000/api")

    deadline = started + 150
    while time.time() < deadline:
        data = get_json("http://localhost:9090/api/v1/alerts")
        alerts = data.get("data", {}).get("alerts", [])
        matching = [
            a for a in alerts
            if a.get("labels", {}).get("alertname") == "FrontendGenerateJourneyBroken"
        ]
        if matching and matching[0].get("state") == "firing":
            elapsed = round(time.time() - started, 1)
            print(f"[PASS] FrontendGenerateJourneyBroken FIRED in {elapsed}s (SLA: <300s)")
            print(json.dumps(matching[0], indent=2))
            return
        state = matching[0].get("state") if matching else "inactive"
        print(f"[WAIT] elapsed={round(time.time() - started, 1)}s state={state}")
        time.sleep(5)

    restore_config()
    raise TimeoutError("Alert did not reach firing state within 150s")


def restore_config() -> None:
    CONFIG_PATH.write_text(GOOD_CONFIG, encoding="utf-8")
    print("[INFO] Restored frontend/config.js to relative /api; waiting for probe recovery...")
    deadline = time.time() + 90
    while time.time() < deadline:
        res = get_json("http://localhost:9090/api/v1/query?query=studio_synthetic_probe_success")
        vals = res.get("data", {}).get("result", [])
        if vals and vals[0]["value"][1] == "1":
            print("[PASS] Synthetic probe recovered to HEALTHY (studio_synthetic_probe_success=1)")
            return
        time.sleep(5)
    print("[WARN] Probe did not report 1 within 90s; check probe container logs")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["trigger", "restore"])
    args = parser.parse_args()
    if args.action == "trigger":
        trigger_incident()
    else:
        restore_config()


if __name__ == "__main__":
    main()
