#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
test -f .env.telegram
docker exec -i ai_support_db sh -c 'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    < migrations/003_telegram_outbox.sql
docker compose -p ai-support-agent --env-file .env -f docker-compose.yml \
    -f compose.telegram.yml up -d --no-deps telegram-worker
printf 'TELEGRAM_WORKER_STARTED\n'
