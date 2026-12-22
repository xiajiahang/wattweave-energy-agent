#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export COMPOSE_PROJECT_NAME="wattweave-check-$$"
export WATTWEAVE_PORT="${TEST_CHAT_PORT:-18080}" WATTWEAVE_MODE=demo
export MODEL_NAME=test-model LLM_API_KEY=test-only OPENAI_BASE_URL=http://127.0.0.1:8945/v1
compose() { docker compose --env-file /dev/null "$@"; }
trap 'compose down' EXIT
compose up -d --build --wait
compose cp tests/demo_model_stub.py chat:/tmp/demo_model_stub.py
compose exec -d chat sh -c '.venv/bin/python /tmp/demo_model_stub.py >/tmp/stub.log 2>&1'
compose exec -T chat .venv/bin/python -c '
import time,urllib.request
for _ in range(40):
    try:
        urllib.request.urlopen("http://127.0.0.1:8945/openapi.json",timeout=1)
        break
    except OSError:
        time.sleep(.25)
else:
    raise SystemExit("Protocol fixture failed to start")'
node frontend/e2e/compose.cjs || {
  compose exec -T chat tail -30 /tmp/stub.log
  compose logs --tail 35 chat
  exit 1
}
