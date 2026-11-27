#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
compose() {
    docker compose -p ai-support-agent --env-file .env \
        -f docker-compose.yml -f compose.demo.yml -f compose.semantic.yml "$@"
}

compose exec -T ollama ollama pull bge-m3
compose up -d --no-deps app
curl -fsS --retry 12 --retry-all-errors --retry-delay 2 --max-time 5 http://127.0.0.1:8000/health
printf '\n'
compose exec -T app python -m app.knowledge_vectors index
compose exec -T app python - <<'PY'
import asyncio
from app.catalog import connect_catalog
from app.knowledge_vectors import semantic_knowledge_reply

async def check():
    connection = await connect_catalog()
    try:
        result = await semantic_knowledge_reply(connection, "Как узнать, что происходит с моим заказом?")
        print("FAQ_SEARCH_OK" if result and "личном кабинете" in result["reply"] else "FAQ_SEARCH_CHECK")
    finally:
        await connection.close()

asyncio.run(check())
PY
