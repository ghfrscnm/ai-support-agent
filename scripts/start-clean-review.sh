#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
host="$(sed -n 's/^PUBLIC_HOST=//p' .env.public | tail -1)"
test -n "$host"
umask 077
temporary="$(mktemp .env.review-scope.XXXXXX)"
trap 'rm -f -- "$temporary"' EXIT
printf 'REVIEWER_VISIBLE_FROM=%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%S.%6NZ')" > "$temporary"
mv -- "$temporary" .env.review-scope

docker compose -p ai-support-agent --env-file .env --env-file .env.public \
    -f docker-compose.yml -f compose.demo.yml -f compose.semantic.yml -f compose.public.yml \
    up -d --no-deps app
curl -fsS --retry 12 --retry-all-errors --retry-delay 2 --max-time 5 "https://$host/health" >/dev/null
printf 'REVIEW_DEMO_CLEAN\n'
