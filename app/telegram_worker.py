"""Send generic manager alerts from the local database queue."""

import asyncio
import logging
import os
import re

import asyncpg
import httpx

from .catalog import connect_catalog


logger = logging.getLogger(__name__)
NOTICE = "Новое обращение. Откройте панель менеджера."


async def send_notice(client, token, chat_id):
    try:
        response = await client.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": NOTICE},
        )
        if response.is_success and response.json().get("ok") is True:
            return "sent"
        if response.status_code in (400, 401, 403, 404):
            logger.error("Telegram rejected notification: HTTP %d", response.status_code)
            return "failed"
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    return "retry"


async def send_pending(connection, client, token, chat_id):
    async with connection.transaction():
        item = await connection.fetchrow("""
            SELECT id, attempts FROM support_notification_outbox
            WHERE sent_at IS NULL AND failed_at IS NULL AND next_attempt_at <= now()
            ORDER BY next_attempt_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
        """)
        if item is None:
            return False
        result = await send_notice(client, token, chat_id)
        if result == "sent":
            await connection.execute(
                "UPDATE support_notification_outbox SET sent_at = now() WHERE id = $1", item["id"]
            )
            logger.info("Telegram notification delivered")
        elif result == "failed" or item["attempts"] >= 7:
            await connection.execute("""
                UPDATE support_notification_outbox SET attempts = attempts + 1, failed_at = now()
                WHERE id = $1
            """, item["id"])
        else:
            delay = min(240, 5 * 2 ** item["attempts"])
            await connection.execute("""
                UPDATE support_notification_outbox
                SET attempts = attempts + 1, next_attempt_at = now() + $2::integer * interval '1 second'
                WHERE id = $1
            """, item["id"], delay)
    return True


async def run_worker():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    raw_chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-?\d+", raw_chat):
        raise SystemExit("Configure TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID on the server.")
    chat_id = int(raw_chat)
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        while True:
            connection = None
            try:
                connection = await connect_catalog()
                while True:
                    if not await send_pending(connection, client, token, chat_id):
                        await asyncio.sleep(3)
            except (asyncpg.PostgresError, OSError, RuntimeError):
                logger.warning("Notification database unavailable. Retrying.")
                await asyncio.sleep(5)
            finally:
                if connection and not connection.is_closed():
                    await connection.close(timeout=3)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(run_worker())
