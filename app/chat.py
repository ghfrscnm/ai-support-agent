"""Catalog-grounded replies for the first known-product scenario."""

import asyncio
import re

from .catalog import search_catalog
from .discovery import protection_context, protection_reply
from .knowledge import DELIVERY_QUESTION, knowledge_reply
from .store_card import delivery_details, fetch_store_card, relevant_card_details


PRODUCT = re.compile(r"\bmdaemon\b", re.IGNORECASE)
SEATS = re.compile(
    r"\b([1-9]\d{0,5})\s*(?:пользовател\w*|сотрудник\w*|рабоч\w*\s+мест\w*)\b",
    re.IGNORECASE,
)
RENEWAL = re.compile(r"\bпродл\w*", re.IGNORECASE)
NEW_LICENSE = re.compile(r"\bнов\w*\s+лицензи\w*", re.IGNORECASE)
NUMBER_ONLY = re.compile(r"[1-9]\d{0,5}")


async def reply_about_card(card, message):
    store_card = await fetch_store_card(card)
    details = (
        delivery_details(card, store_card) if DELIVERY_QUESTION.search(message)
        else relevant_card_details(card, store_card, message)
    )
    lines = details or ["Не нашёл в данных товара подтверждённого ответа на этот вопрос."]
    url = card["fields"].get("url", [""])[0]
    if url:
        lines.append(f"Карточка: {url}")
    return {"reply": "\n".join(lines), "items": []}


async def reply_to_message(connection, message, history=()):
    named_product = bool(PRODUCT.search(message))
    last_named_product = max(
        (index for index, previous in enumerate(history) if PRODUCT.search(previous)),
        default=-1,
    )
    context = protection_context(message, history[last_named_product + 1:])
    product_delivery = bool(
        DELIVERY_QUESTION.search(message)
        and (named_product or (last_named_product >= 0 and not context))
    )
    if not product_delivery:
        sourced_answer = knowledge_reply(message)
        if sourced_answer:
            return sourced_answer
    if not named_product:
        if context:
            return await protection_reply(connection, context, describe_card)

    seats = SEATS.search(message)
    renewal = bool(RENEWAL.search(message))
    new_license = bool(NEW_LICENSE.search(message))
    number = NUMBER_ONLY.fullmatch(message.strip())
    count = seats.group(1) if seats else message.strip() if number else None
    has_product = named_product
    if (not has_product and (count or renewal or new_license or product_delivery)) or (
        product_delivery and not count
    ):
        for previous in reversed(history):
            if not renewal and not new_license:
                renewal = bool(RENEWAL.search(previous))
                new_license = bool(NEW_LICENSE.search(previous))
            if count is None:
                previous_seats = SEATS.search(previous)
                if previous_seats:
                    count = previous_seats.group(1)
                elif NUMBER_ONLY.fullmatch(previous.strip()):
                    count = previous.strip()
            if PRODUCT.search(previous):
                has_product = True
                break
    if not has_product:
        return {
            "reply": "Назовите продукт или опишите задачу. Можно подобрать MDaemon или обсудить защиту почты и файлов.",
            "items": [],
        }
    if not count:
        return {"reply": "На сколько пользователей нужна лицензия MDaemon?", "items": []}

    cards = await search_catalog(connection, f"MDaemon Messaging Server {count}", limit=50)
    items = [
        card for card in cards
        if (capacity := SEATS.search(card["name"])) and capacity.group(1) == count
    ]
    if not items:
        return {
            "reply": f"В каталоге не нашёл подтверждённую лицензию MDaemon на {count} пользователей.",
            "items": [],
        }

    if renewal or new_license:
        matching = [card for card in items if bool(RENEWAL.search(card["name"])) == renewal]
        if not matching:
            requested = "продление" if renewal else "новую лицензию"
            return {
                "reply": f"В каталоге не нашёл {requested} MDaemon на {count} пользователей.",
                "items": [],
            }
        items = matching

    if product_delivery:
        lines = []
        store_cards = await asyncio.gather(*(fetch_store_card(card) for card in items))
        for card, store_card in zip(items, store_cards):
            name = "Продление" if RENEWAL.search(card["name"]) else "Новая лицензия"
            details = ". ".join(delivery_details(card, store_card))
            url = card["fields"].get("url", [""])[0]
            lines.append(f"{name} MDaemon на {count} пользователей. {details}."
                         + (f" Карточка: {url}" if url else ""))
        return {"reply": "\n".join(lines), "items": []}

    lines = [f"В каталоге есть варианты MDaemon Messaging Server на {count} пользователей."]
    lines.extend(describe_card(card) for card in items)

    if any(RENEWAL.search(card["name"]) for card in items) and any(
        not RENEWAL.search(card["name"]) for card in items
    ):
        lines.append("Вам нужна новая лицензия или продление подписки на обновления?")
    return {"reply": "\n".join(lines), "items": items}


def describe_card(card):
    fields = card["fields"]
    details = []
    raw_price = fields.get("price", [""])[0]
    if raw_price and raw_price not in {"0", "0.00"}:
        currency = fields.get("currencyId", [""])[0]
        details.append(f"цена {raw_price} {'₽' if currency in {'RUR', 'RUB'} else currency}".strip())
    availability = card["attributes"].get("available")
    if availability in {"true", "false"}:
        details.append("доступно по каталогу" if availability == "true" else "в каталоге отмечено недоступным")
    for param in fields.get("param", []):
        if param["attributes"].get("name") == "Способ доставки":
            value = param["value"]
            if value and value.casefold() != "другое или отсутствует":
                details.append(f"способ доставки — {value.lower()}")
    line = card["name"]
    if details:
        line += " — " + ", ".join(dict.fromkeys(details))
    url = fields.get("url", [""])[0]
    if url:
        line += f". Карточка: {url}"
    return line
