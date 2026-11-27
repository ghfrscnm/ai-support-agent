#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
docker exec -i ai_support_db sh -c 'exec psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
    < migrations/002_support_invoices.sql
docker restart ai_support_app
curl -fsS --retry 12 --retry-all-errors --retry-delay 2 --max-time 5 http://127.0.0.1:8000/health
printf '\nINVOICE_REGISTER_READY\n'
