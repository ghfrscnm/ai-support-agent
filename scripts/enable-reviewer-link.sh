#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
host="$(sed -n 's/^PUBLIC_HOST=//p' .env.public | tail -1)"
test -n "$host"
umask 077
if [[ $# -gt 1 || ( $# -eq 1 && "$1" != "--rotate" ) ]]; then
    printf 'Usage: %s [--rotate]\n' "$0" >&2
    exit 2
fi

token=""
expires=""
if [[ -f .env.review-link ]]; then
    token="$(sed -n 's/^REVIEWER_LINK_TOKEN=//p' .env.review-link | tail -1)"
    expires="$(sed -n 's/^REVIEWER_LINK_EXPIRES_AT=//p' .env.review-link | tail -1)"
fi
if [[ "ARG{1:-}" == "--rotate" || ! "$token" =~ ^[0-9a-f]{64}$ || ! "$expires" =~ ^[0-9]{1,12}$ ]] || (( 10#$expires <= $(date +%s) )); then
    token="$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
    expires="$(TZ=Asia/Yekaterinburg date -d '+1 month' +%s)"
    temporary="$(mktemp .env.review-link.XXXXXX)"
    trap 'rm -f -- "$temporary"' EXIT
    printf 'REVIEWER_LINK_TOKEN=%s\nREVIEWER_LINK_EXPIRES_AT=%s\n' "$token" "$expires" > "$temporary"
    mv -- "$temporary" .env.review-link
fi

docker compose -p ai-support-agent --env-file .env --env-file .env.public \
    -f docker-compose.yml -f compose.demo.yml -f compose.semantic.yml -f compose.public.yml \
    up -d --no-deps app
curl -fsS --retry 12 --retry-all-errors --retry-delay 2 --max-time 5 "https://$host/review" >/dev/null
printf '\nПРИВАТНАЯ ССЫЛКА ДЛЯ ЖЮРИ (действует до %s по Екатеринбургу)\nhttps://%s/review#%s\n' \
    "$(TZ=Asia/Yekaterinburg date -d "@$expires" '+%d.%m.%Y %H:%M')" "$host" "$token"
