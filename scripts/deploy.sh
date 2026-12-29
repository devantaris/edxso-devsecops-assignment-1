#!/usr/bin/env bash
set -euo pipefail

SHA="$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"
if [ ! -f .env ]; then
  echo "Missing .env file." >&2
  exit 1
fi

PREV_TAG="$(grep -E '^IMAGE_TAG=' .env | cut -d= -f2- || echo dev)"
echo "$PREV_TAG" > .last_deployed_tag

python3 -c "
p = open('.env').read()
import re
p = re.sub(r'^IMAGE_TAG=.*$', 'IMAGE_TAG=$SHA', p, flags=re.M)
open('.env', 'w').write(p)
"

docker compose build api worker reconciler probe
docker compose up -d
sleep 5
if ! ./scripts/smoke.sh; then
  echo "Smoke check failed; rolling back to ${PREV_TAG}" >&2
  ./scripts/rollback.sh "$PREV_TAG"
  exit 1
fi
echo "Deploy ${SHA} verified."
