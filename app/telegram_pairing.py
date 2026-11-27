"""Pair a dedicated Telegram bot with one verified private manager chat."""

from getpass import getpass
import os
from pathlib import Path
import re
from secrets import token_urlsafe
import time

import httpx


def paired_chat(updates, code):
    for update in updates:
        message = update.get("message", {})
        chat = message.get("chat", {})
        if (
            chat.get("type") == "private" and isinstance(chat.get("id"), int)
            and message.get("text") == "/start " + code
        ):
            return chat["id"]
    return None


def api_call(client, method, payload=None):
    response = client.post(method, json=payload or {})
    if response.status_code == 409:
        raise ValueError("Telegram is already delivering updates for this bot elsewhere. Use a dedicated bot.")
    if not response.is_success:
        raise ValueError(f"Telegram returned HTTP {response.status_code}.")
    result = response.json()
    if result.get("ok") is not True:
        raise ValueError("Telegram did not accept the request.")
    return result["result"]


def pair_bot():
    target = Path(".env.telegram")
    if target.exists():
        raise SystemExit("Bot settings already exist on this server.")
    token = getpass("Токен от BotFather (ввод скрыт): ").strip()
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token):
        raise SystemExit("Токен не похож на токен Telegram-бота.")

    code = token_urlsafe(16)
    try:
        with httpx.Client(
            base_url=f"https://api.telegram.org/bot{token}/", timeout=25, trust_env=False
        ) as client:
            info = api_call(client, "getMe")
            username = info.get("username", "")
            if not re.fullmatch(r"[A-Za-z0-9_]{5,64}", username):
                raise ValueError("Не удалось определить имя бота.")
            print(f"Откройте в Telegram эту ссылку и нажмите Start: https://t.me/{username}?start={code}")
            offset = None
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                params = {"timeout": 15, "allowed_updates": ["message"]}
                if offset is not None:
                    params["offset"] = offset
                updates = api_call(client, "getUpdates", params)
                if chat_id := paired_chat(updates, code):
                    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w", encoding="utf-8") as settings:
                        settings.write(f"TELEGRAM_BOT_TOKEN={token}\nTELEGRAM_CHAT_ID={chat_id}\n")
                    print("TELEGRAM_CREDENTIALS_READY")
                    return
                if updates:
                    offset = max(update["update_id"] for update in updates) + 1
    except ValueError as error:
        raise SystemExit(str(error)) from None
    except (httpx.HTTPError, OSError, KeyError, TypeError):
        raise SystemExit("Не удалось связаться с Telegram или сохранить настройки.") from None
    raise SystemExit("Telegram не получил подтверждение за три минуты. Запустите привязку повторно.")


if __name__ == "__main__":
    pair_bot()
