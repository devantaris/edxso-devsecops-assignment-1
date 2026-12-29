#!/usr/bin/env bash
set -euo pipefail

TARGET_TAG="${1:-}"
if [ -z "$TARGET_TAG" ]; then
  TARGET_TAG="$(cat .last_deployed_tag)"
fi

python3 -c "
import re
p = open('.env').read()
p = re.sub(r'^IMAGE_TAG=.*$', 'IMAGE_TAG=${TARGET_TAG}', p, flags=re.M)
open('.env', 'w').write(p)
"

docker compose up -d --no-build
sleep 5
./scripts/smoke.sh
echo "Rollback to ${TARGET_TAG} complete."
