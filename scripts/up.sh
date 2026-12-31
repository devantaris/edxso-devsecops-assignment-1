#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo "Creating local .env from .env.example with fresh local secrets..."
  python3 - <<'PY'
import secrets
from pathlib import Path

text = Path(".env.example").read_text(encoding="utf-8")
replacements = {
    "change-me-postgres-admin-password": secrets.token_hex(24),
    "change-me-app-db-password": secrets.token_hex(24),
    "change-me-redis-password": secrets.token_hex(24),
    "change-me-generate-at-least-32-random-bytes-here": secrets.token_hex(48),
    "change-me-fictional-demo-password": "DemoStudio!2026",
    "change-me-synthetic-probe-password": secrets.token_hex(24),
    "change-me-grafana-password": "admin-local-only",
}
for k, v in replacements.items():
    text = text.replace(k, v)
Path(".env").write_text(text, encoding="utf-8")
PY
  echo "Generated local .env (gitignored)."
fi

docker compose up -d --build

echo "Waiting for API edge health check..."
for _ in $(seq 1 30); do
  if curl -fsS "http://localhost:8080/api/health" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

./scripts/smoke.sh

DEMO_PW="$(grep -E '^DEMO_USER_PASSWORD=' .env | cut -d= -f2-)"
echo ""
echo "Stack is running and smoke-tested:"
echo "  Studio UI:   http://localhost:8080"
echo "  Grafana:     http://127.0.0.1:3000"
echo "  Prometheus:  http://127.0.0.1:9090/alerts"
echo ""
echo "Sign in right away:"
echo "  1) Click 'Create account' on http://localhost:8080 for 10 fresh trial credits, OR"
echo "  2) Click 'Fill Alice' (alice@fictional.edxso.demo) with DEMO_USER_PASSWORD: ${DEMO_PW}"
echo ""
echo "Run full verification suites:"
echo "  python3 scripts/verify_part_a.py   # idempotency, retries, refunds, SIGKILL recovery"
echo "  python3 scripts/verify_part_b.py   # Postgres RLS, Nginx 429/403, RBAC, alerts"
