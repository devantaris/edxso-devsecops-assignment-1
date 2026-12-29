#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://localhost:8080}"
if [ ! -f .env ]; then
  echo "Missing .env file. Copy .env.example to .env first." >&2
  exit 1
fi
set -a; source .env; set +a

echo "1/4 Checking /config.js for disallowed localhost references..."
CFG="$(curl -fsS "${BASE_URL}/config.js")"
if echo "$CFG" | grep -qiE "localhost|127\.0\.0\.1"; then
  echo "FAIL: /config.js contains localhost reference" >&2
  exit 1
fi

echo "2/4 Checking /api/health..."
curl -fsS "${BASE_URL}/api/health" | grep -q '"status":"ok"'

echo "3/4 Logging in as fictional creator alice@fictional.edxso.demo..."
TOKEN="$(curl -fsS -X POST "${BASE_URL}/api/auth/login" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"alice@fictional.edxso.demo\",\"password\":\"${DEMO_USER_PASSWORD}\"}" \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])")"

echo "4/4 Submitting idempotent job and verifying replay..."
IDEM_KEY="smoke-$(date +%s)"
PAYLOAD='{"product_name":"EDXSO Smart Class Kit","target_audience":"K-12 Principals","prompt":"Smoke test ad generation for reliability verification.","simulated_duration_sec":5,"simulate_fail_times":0}'

J1="$(curl -fsS -X POST "${BASE_URL}/api/generate" -H "Authorization: Bearer ${TOKEN}" -H "Idempotency-Key: ${IDEM_KEY}" -H 'Content-Type: application/json' -d "${PAYLOAD}")"
J2="$(curl -fsS -X POST "${BASE_URL}/api/generate" -H "Authorization: Bearer ${TOKEN}" -H "Idempotency-Key: ${IDEM_KEY}" -H 'Content-Type: application/json' -d "${PAYLOAD}")"

python3 -c "
import sys, json
a, b = json.loads(sys.argv[1]), json.loads(sys.argv[2])
assert a['job_id'] == b['job_id'] and b['replayed'] is True, (a, b)
print('Smoke check PASSED:', a['job_id'])
" "$J1" "$J2"
