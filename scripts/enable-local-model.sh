#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
test -f .env
test -f compose.demo.yml

compose() {
    docker compose -p ai-support-agent --env-file .env \
        -f docker-compose.yml -f compose.demo.yml -f compose.semantic.yml "$@"
}

compose up -d --no-deps ollama
for attempt in {1..12}; do
    if compose exec -T ollama ollama list >/dev/null 2>&1; then
        break
    fi
    sleep 2
done
compose exec -T ollama ollama pull qwen2.5:1.5b
compose up -d --no-deps app
curl -fsS --retry 12 --retry-all-errors --retry-delay 2 --max-time 5 http://127.0.0.1:8000/health
printf '\n'
compose exec -T app python - <<'PY'
import asyncio
from app.semantic_router import interpret_locally

intent = asyncio.run(interpret_locally("Здравствуйте!", [], []))
if intent is None:
    raise SystemExit("LOCAL_MODEL_CHECK_FAILED: chat remains available with rules")
print("LOCAL_MODEL_OK", intent.action)
PY
