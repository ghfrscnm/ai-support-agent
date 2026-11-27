"""Execute a validated evidence plan over product offers."""

import re

from .catalog import related_offers, search_catalog
from .quote import catalog_price
from .semantic_router import CatalogPlan, plan_catalog_question
from .store_card import delivery_details, fetch_store_card


FIELDS = {
    "capacity": ("Размеры пакетов", r"пользовател|сотрудник|рабоч\w+\s+мест|количество\s+(?:узлов|устройств)|размер\w*\s+пакет"),
    "term": ("Сроки лицензий и подписок", r"срок\w*.{0,18}(?:подписк|лицензи|действ)|(?:срок|период)\b(?!\s+(?:достав|постав))|на\s+какой\s+срок|сколько\s+(?:месяц|лет)"),
    "platform": ("Операционные системы", r"платформ|совместим|операционн\w+\s+систем|windows|linux|ubuntu|debian|macos|линукс"),
    "license": ("Типы лицензий", r"тип\w*\s+лицензи|каки[её]\s+верс\w*|чем\s+отлича|продлени"),
    "price": ("Цены по каталогу", r"цен[аыуе]|стоимост|стоит"),
    "availability": ("Наличие", r"в\s+наличии|доступност"),
    "delivery": ("Доставка", r"доставк|поставк|доставят"),
}
COMPARISON = re.compile(r"\b(?:сравн\w*|отлича\w*|разниц\w*)\b", re.IGNORECASE)
ENUMERATION = re.compile(r"\b(?:каки[её]|каких|на\s+сколько|перечисл\w*|список)\b", re.IGNORECASE)
QUESTION = re.compile(
    r"\b(?:какие|какой|какая|каких|сколько|есть\s+ли|подойд\w*|подход\w*|поддерж\w*|"
    r"совместим\w*|работа\w*|покаж\w*|доступн\w*)\b",
    re.IGNORECASE,
)
PLATFORM = re.compile(r"\b(windows|linux|ubuntu|debian|macos|линукс)\b", re.IGNORECASE)
CAPACITY = re.compile(r"\b(\d+)\s*(?:пользовател\w*|рабоч\w+\s+мест\w*)\b", re.IGNORECASE)
UNSET = {"", "другое или отсутствует", "не указано", "—"}


def evidence_question(message):
    fields = [field for field, (_, pattern) in FIELDS.items() if re.search(pattern, message, re.IGNORECASE)]
    if COMPARISON.search(message):
        return "compare", fields
    if PLATFORM.search(message) and QUESTION.search(message):
        return "check_compatibility", ["platform"]
    if QUESTION.search(message):
        return "list_values", fields
    return None


def card_fields(card):
    fields = card["fields"]
    data = {}
    for field in fields.get("param", []):
        if isinstance(field, dict):
            label = field["attributes"].get("name", "").casefold()
            value = field["value"].strip()
            if label and value.casefold() not in UNSET:
                data.setdefault(label, value)
    for line in fields.get("description", [""])[0].split("•"):
        label, separator, value = line.partition(":")
        if separator and value.strip().casefold() not in UNSET:
            data.setdefault(label.strip().casefold(), value.strip())
    return data


def field_value(card, info, field):
    if field == "capacity":
        if size := CAPACITY.search(card["name"]):
            return size[1]
        return info.get("к-во пользователей") or info.get("к-во пользователей до")
    if field == "term":
        return info.get("срок действия") or info.get("срок подписки")
    if field == "platform":
        return info.get("операционная система") or info.get("платформа") or info.get("совместимая архитектура/платформа")
    if field == "license":
        return info.get("версия") or info.get("тип лицензии")
    if field == "price":
        amount = catalog_price(card)
        return f"{amount:,.2f} ₽".replace(",", " ").replace(".", ",") if amount is not None else None
    if field == "availability":
        available = card["attributes"].get("available")
        return {"true": "Доступно по каталогу", "false": "Отмечено недоступным"}.get(available)
    if field == "delivery":
        method = info.get("способ доставки") or info.get("тип поставки")
        deadline = info.get("срок доставки") or info.get("срок поставки")
        if method or deadline:
            return f"{method + ', ' if method else ''}{deadline or 'срок не подтверждён'}"
    return None


def card_link(card):
    url = card["fields"].get("url", [""])[0]
    return f"\nКарточка: {url}" if url else ""


async def answer_catalog_question(connection, message, history, dialogue, *, family=None, selected=None, capacity=None):
    evidence = evidence_question(message)
    if not evidence or (selected is None and not family):
        return None
    action, requested = evidence
    scope = selected["name"] if selected else family
    plan = await plan_catalog_question(message, history, dialogue, scope)
    if not plan or (requested and not set(requested).intersection(plan.fields)) or (
        (action in {"compare", "check_compatibility"} or (requested and ENUMERATION.search(message)))
        and action != plan.action and plan.action != "clarify"
    ):
        if not requested and action != "compare":
            return None
        plan = CatalogPlan(action=action, fields=requested or ["license", "term", "price"])
    if plan.action == "clarify" and not requested:
        return {"reply": "По каким параметрам сравнить варианты: срок, платформу, число пользователей или цену?", "items": []}
    if plan.action == "clarify":
        plan = CatalogPlan(action=action, fields=requested)
    fields = list(dict.fromkeys([*requested, *plan.fields])) if requested else plan.fields
    if not fields:
        return {"reply": "Какую характеристику товара нужно проверить?", "items": []}

    if selected:
        cards = await related_offers(connection, selected)
    else:
        cards = await search_catalog(connection, family, limit=50)
        search_terms = set(re.findall(r"[^\W_]+", family.casefold()))
        cards = [card for card in cards if search_terms <= set(re.findall(r"[^\W_]+", card["name"].casefold()))]
    active = [card for card in cards if card["attributes"].get("available") == "true"]
    rows = [(card, card_fields(card)) for card in (cards if plan.action == "compare" else active)]
    if capacity:
        rows = [(card, info) for card, info in rows if field_value(card, info, "capacity") == capacity]

    if plan.action == "check_compatibility":
        match = PLATFORM.search(message)
        if not match:
            return {"reply": "Какую операционную систему нужно проверить?", "items": []}
        platform = match[0]
        target = platform.casefold().replace("линукс", "linux")
        matches = []
        for card, info in rows:
            value = field_value(card, info, "platform")
            if value and re.search(rf"\b{re.escape(target)}\b", value, re.IGNORECASE):
                matches.append((card, value))
        if not matches:
            return {"reply": f"Среди найденных доступных предложений «{scope}» не удалось подтвердить поддержку {platform}.", "items": []}
        shown = matches[:3]
        lines = [f"В найденных карточках указана поддержка {platform}:"]
        lines.extend(f"{card['name']} — платформа: {value}.{card_link(card)}" for card, value in shown)
        return {"reply": "\n".join(lines), "items": [card for card, _ in shown]}

    if plan.action == "compare":
        scope_note = f" на {capacity} пользователей" if capacity else ""
        lines = [f"Сравнение предложений «{scope}»{scope_note} по данным каталога:"]
        shown = []
        for card, info in rows:
            parts = [f"{FIELDS[field][0]} — {value}" for field in fields if (value := field_value(card, info, field))]
            if parts:
                lines.append(f"{card['name']}. " + ". ".join(part.rstrip(".") for part in parts) + "." + card_link(card))
                shown.append(card)
            if len(shown) == 3:
                break
        if shown:
            return {"reply": "\n".join(lines), "items": shown}

    if fields == ["delivery"] and selected:
        live = await fetch_store_card(selected)
        return {"reply": ". ".join(delivery_details(selected, live)) + "." + card_link(selected), "items": []}

    lines = [f"По найденным предложениям «{scope}»:"]
    for field in fields:
        values = {value for card, info in rows if (value := field_value(card, info, field))}
        if values:
            ordered = sorted(values, key=int) if all(value.isdecimal() for value in values) else sorted(values)
            lines.append(f"{FIELDS[field][0]}: " + ", ".join(ordered).rstrip(".") + ".")
        else:
            lines.append(f"{FIELDS[field][0]}: не удалось подтвердить по найденным карточкам.")
    return {"reply": "\n".join(lines), "items": []}
