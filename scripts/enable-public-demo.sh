#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
host="${1:-}"
expected_ip="${2:-}"
if [[ ! "$expected_ip" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
    printf '%s\n' 'Specify the public IPv4 address as the second argument.' >&2
    exit 2
fi
if [[ "$host" != "$expected_ip" ]]; then
    if [[ ! "$host" =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}$ ]] || [[ "$host" == *..* ]]; then
        printf '%s\n' 'Specify the public IP or DNS name of the demo.' >&2
        exit 2
    fi
    if ! getent ahostsv4 "$host" | awk '{print $1}' | grep -Fx "$expected_ip" >/dev/null; then
        printf 'DNS for %s does not point to the expected IPv4 address.\n' "$host" >&2
        exit 2
    fi
fi

umask 077
if [[ ! -f .env.public ]]; then
    password="$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')"
    printf 'PUBLIC_HOST=%s\nREVIEWER_USERNAME=reviewer\nREVIEWER_PASSWORD=%s\n' "$host" "$password" > .env.public
elif ! grep -Fxq "PUBLIC_HOST=$host" .env.public; then
    printf '%s\n' 'The hostname differs from .env.public. Keep the existing demo configuration or update it explicitly.' >&2
    exit 2
fi

compose() {
    docker compose -p ai-support-agent --env-file .env --env-file .env.public \
        -f docker-compose.yml -f compose.demo.yml -f compose.semantic.yml -f compose.public.yml "$@"
}

compose config --quiet
listeners="$(ss -H -ltn '( sport = :80 or sport = :443 )')"
if [[ -n "$listeners" ]] && [[ -z "$(compose ps --status running --quiet caddy)" ]]; then
    printf '%s\n' 'Port 80 or 443 is already in use. Existing services were left running.' "$listeners" >&2
    exit 2
fi
compose pull caddy
compose run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile
compose up -d --no-deps --wait db
compose up -d --no-deps app caddy
curl -fsS --retry 12 --retry-all-errors --retry-delay 3 --max-time 6 "https://$host/health"
printf '\nHTTPS_DEMO_READY https://%s/chat\n' "$host"
