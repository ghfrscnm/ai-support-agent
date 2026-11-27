"""Catalog-grounded replies for the first known-product scenario."""

import asyncio
from difflib import get_close_matches
import re

from .catalog import category_examples, list_catalog_categories, search_catalog
from .discovery import ALTERNATIVE, protection_context, protection_reply
from .escalation import Handoff
from .knowledge import DELIVERY_QUESTION, knowledge_reply
from .knowledge_vectors import semantic_knowledge_reply
from .quote import catalog_price
from .semantic_router import interpret_locally, semantic_enabled
from .store_card import delivery_details, fetch_store_card, relevant_card_details


PRODUCT = re.compile(r"\bmdaemon\b", re.IGNORECASE)
MDAEMON_SPOKEN_NAME = re.compile(
    r"\b(?:м[-\s]?(?:деймон|дэймон|демон)|(?:деймон|дэймон|демон)\s+мессенджер\w*)\b",
    re.IGNORECASE,
)
SEATS = re.compile(
    r"\b([1-9]\d{0,5}|[1-9]\d{0,2}[ \u00a0\u202f]\d{3})"
    r"\s*(?:пользовател\w*|сотрудник\w*|человек|рабоч\w*\s+мест\w*)\b",
    re.IGNORECASE,
)
RENEWAL = re.compile(r"\bпродл\w*", re.IGNORECASE)
NEW_LICENSE = re.compile(r"\bнов\w*\s+лицензи\w*", re.IGNORECASE)
SHORT_NEW_LICENSE = re.compile(r"(?:мне\s+)?(?:нужна\s+)?нов(?:ая|ую)[.!?]*", re.IGNORECASE)
SHORT_HEADCOUNT = re.compile(r"(?:на\s+)?([1-9]\d{0,5})[?.!]*", re.IGNORECASE)
PACKAGE_SIZES = re.compile(
    r"\bсколько\s+(?:пользовател\w*|сотрудник\w*|человек)\b.{0,65}\b(?:пакет\w*|лицензи\w*|вариант\w*)\b"
    r"|\b(?:пакет\w*|лицензи\w*|вариант\w*)\b.{0,65}\bна\s+сколько\s+(?:пользовател\w*|сотрудник\w*|человек)\b"
    r"|\bкакие\s+(?:(?:ещ[её]|другие)\s+)?(?:пакет\w*|размер\w*\s+пакет\w*)\b",
    re.IGNORECASE,
)
PRICE_QUESTION = re.compile(r"\b(?:цен\w*|стоит|стоимост\w*|оптом|оптов\w*)\b", re.IGNORECASE)
WHOLESALE = re.compile(r"\bопт(?:ом|ов\w*)\b", re.IGNORECASE)
QUOTE_REQUEST = re.compile(r"\b(?:кп|коммерческ\w+\s+предложени\w*)\b", re.IGNORECASE)
INVOICE_REQUEST = re.compile(
    r"\b(?:хочу|нужен|дайте|выстав\w*|сдела\w*|сформиру\w*|пришл\w*)\s+сч[её]т\b",
    re.IGNORECASE,
)
PURCHASE_QUERY = re.compile(
    r"^(?:а\s+)?(?:вы\s+)?(?:у вас\s+|мне\s+)?(?:есть\s+(?:ли\s+)?|прода[её]те\s+|можно\s+купить\s+|"
    r"ищу\s+|хочу\s+купить\s+|нуж(?:ен|на|ны)\s+)(?P<after>.+)$"
    r"|^(?:а\s+)?(?P<before>.+?)\s+(?:вы\s+)?(?:прода[её]те|есть(?:\s+у вас)?)$",
    re.IGNORECASE,
)
SHOPPING_VERB = re.compile(r"\b(?:прода[её]те|купить|ищу)\b", re.IGNORECASE)
ASSORTMENT = re.compile(
    r"\b(?:ассортимент\w*|категори\w+\s+товар\w*)\b"
    r"|\bчто\b.{0,40}\b(?:прода[её]те|прода[её]тся|продать|купить)\b"
    r"|^(?:а\s+)?что\b.{0,50}\b(?:заказать|заказывают)\b"
    r"|\bкакие\s+(?:товары|продукты|категории)\b"
    r"|^(?:(?:покажите|назовите)\s+)?(?:(?:другие|все|ещ[её])\s+)?категории[?!.]*$",
    re.IGNORECASE,
)
SHORT_ASSORTMENT = re.compile(r"^(?:а\s+)?каки[её]\s*$", re.IGNORECASE)
UNRESOLVED_REFERENCE = re.compile(
    r"^(?:а\s+)?(?:(?:что\s+насч[её]т|покажите|какие)\s+)?"
    r"(?:остальн\w*|другие|ещ[её]|те|другой\s+вариант)$",
    re.IGNORECASE,
)
UNSPECIFIED_PRODUCTS = re.compile(
    r"^(?:(?:покажите|интересуют)\s+)?(?:(?:другие|ещ[её])\s+)?(?:товары|варианты|примеры)$",
    re.IGNORECASE,
)
RECHECK = re.compile(r"\b(?:если\s+подумать|перепровер\w*|провер\w*\s+ещ[её]\s+раз)\b", re.IGNORECASE)
TYPED_QUESTION_MARK = re.compile(
    r"\b(есть|какие|прода[её]те|купить|сколько|стоит)7\s*$", re.IGNORECASE
)
JOINED_QUESTION_WORDS = re.compile(r"\b(что|где|как)(у|вы|мне|вам)\b", re.IGNORECASE)
GENERIC_SEARCH_WORDS = {
    "брать", "взять", "выбрать", "есть", "заказать", "ищу", "купить", "можно",
    "мочь", "можете", "могу", "получить", "продавать", "продаете", "продаёте",
    "продать", "товар", "товары", "чего", "чем", "хочу",
}
ORDINAL_CATEGORY = re.compile(
    r"\b(перв\w*|втор\w*|треть\w*|четв[её]рт\w*|пят\w*|шест\w*|седьм\w*|восьм\w*)"
    r"\s+(?:категори\w*|вариант\w*|пункт\w*)\b", re.IGNORECASE
)
ORDINAL_PREFIXES = ("перв", "втор", "треть", "четверт", "пят", "шест", "седьм", "восьм")
SHORT_ORDINAL = re.compile(
    r"^(?:а\s+)?(?:покаж(?:и|ите)\s+)?([а-яё]+)(?:\s+покаж(?:и|ите))?[?!.]*$",
    re.IGNORECASE,
)
ORDINAL_FORMS = {
    prefix + ending: index
    for index, prefix in enumerate(ORDINAL_PREFIXES)
    for ending in ("ая", "ую", "ое", "ый", "ой", "я", "ю", "е", "ий")
}


def normalize_question(message):
    text = JOINED_QUESTION_WORDS.sub(r"\1 \2", " ".join(message.split()))
    text = MDAEMON_SPOKEN_NAME.sub("MDaemon", text)
    return TYPED_QUESTION_MARK.sub(r"\1?", text)


def clarify_reference(message):
    text = message.rstrip("?!., ").strip()
    if UNRESOLVED_REFERENCE.fullmatch(text):
        return {"reply": "Вы про другие категории или про другие товары в какой-то категории?", "items": []}
    if UNSPECIFIED_PRODUCTS.fullmatch(text):
        return {"reply": "Из какой категории показать товары? Напишите её название.", "items": []}
    return None


def purchase_query(message):
    match = PURCHASE_QUERY.fullmatch(message.strip().rstrip("?!.,"))
    return (match["after"] or match["before"]).strip() if match else None


def matches_product_name(card, query):
    terms = re.findall(r"[^\W_]+", query.casefold())
    name = re.findall(r"[^\W_]+", card["name"].casefold())
    category = re.findall(r"[^\W_]+", card.get("category", "").casefold())
    if len(terms) == 1 and re.fullmatch(r"[а-яё]+", terms[0]):
        # A product that merely mentions the requested item is not a match.
        return terms == name[:1] or terms[0] in category
    return bool(terms) and (set(terms) <= set(name) or set(terms) <= set(category))


CATEGORY_FILLERS = {
    "а", "в", "вы", "для", "за", "и", "из", "или", "как", "какие", "мне",
    "на", "о", "по", "про", "с", "у", "что", "это", "есть", "интересует", "покажите",
    "давай", "давайте", "хочу", "пожалуйста",
}
CATEGORY_ENDING = re.compile(r"(?:иями|ами|ями|ого|ему|ыми|ими|ах|ях|ов|ев|ей|а|ы|и|у|е|я)$")


def category_tokens(text):
    # Lowercase «по» is a preposition. Uppercase ПО abbreviates software.
    text = re.sub(r"\bПО\b", "программное обеспечение", text)
    text = re.sub(r"\bОС\b|\bоперационк\w*\b", "операционные системы", text, flags=re.IGNORECASE)
    text = re.sub(r"\bимпортозамещ\w*\b", "импортозамещение", text, flags=re.IGNORECASE)
    return [
        CATEGORY_ENDING.sub("", word) if len(word) >= 5 else word
        for word in re.findall(r"[^\W_]+", text.casefold()) if word not in CATEGORY_FILLERS
    ]


def matching_categories(message, categories):
    question = category_tokens(message)
    if not question:
        return []
    question_words = set(question)
    candidates = []
    for category in categories:
        words = category_tokens(category)
        if not words:
            continue
        if f" {' '.join(words)} " in f" {' '.join(question)} ":
            score = (2, len(words))
        elif question_words <= set(words):
            score = (1, len(question_words))
        else:
            continue
        candidates.append((score, category))
    if not candidates:
        return []
    best = max(score for score, _ in candidates)
    return [category for score, category in candidates if score == best]


def category_mentioned(message, categories):
    matches = matching_categories(message, categories)
    return matches[0] if len(matches) == 1 else None


def category_position(message):
    selection = ORDINAL_CATEGORY.search(message)
    if selection:
        ordinal = selection[1].casefold().replace("ё", "е")
        return next(i for i, prefix in enumerate(ORDINAL_PREFIXES) if ordinal.startswith(prefix))
    short = SHORT_ORDINAL.fullmatch(message)
    if short:
        ordinal = short[1].casefold().replace("ё", "е")
        if ordinal in ORDINAL_FORMS:
            return ORDINAL_FORMS[ordinal]
        if "покаж" in message.casefold():
            matches = get_close_matches(ordinal, ORDINAL_FORMS, n=3, cutoff=.83)
            positions = {ORDINAL_FORMS[match] for match in matches}
            if len(positions) == 1:
                return positions.pop()
    return None


def category_by_position(index, dialogue, categories):
    for turn in reversed(dialogue):
        if turn.role != "assistant":
            continue
        displayed = [line[2:].strip() for line in turn.content.splitlines() if line.startswith("• ")]
        if displayed and all(category in categories for category in displayed):
            return displayed[index] if index < len(displayed) else None
    return None


def show_categories(categories):
    if not categories:
        return {"reply": "Сейчас не удалось получить список категорий из каталога.", "items": []}
    return {
        "reply": "Вот несколько категорий из каталога Softline:\n"
                 + "\n".join(f"• {category}" for category in categories)
                 + "\nКакая категория вас интересует?",
        "items": [],
    }


async def show_category(connection, category):
    cards = await category_examples(connection, category)
    lines = [f"В каталоге это категория «{category}»."]
    if "строительн" in category.casefold() and "программное обеспечение" in category.casefold():
        lines = [
            "Строительное ПО помогает проектировать здания, готовить чертежи и рассчитывать сметы. "
            "Дом строят люди, а программа помогает им подготовить проект и расчёты."
        ]
    if cards:
        lines.append("Примеры из каталога:")
        lines.extend(describe_card(card) for card in cards)
    return {"reply": "\n".join(lines), "items": cards}


async def search_products(connection, query):
    candidates = await search_catalog(connection, query, limit=30)
    cards = [card for card in candidates if matches_product_name(card, query)][:5]
    if not cards:
        return {
            "reply": f"По запросу «{query}» я не нашёл подтверждённой позиции в каталоге Softline. "
                     "Можно проверить другое название или артикул.",
            "items": [],
        }
    lines = [f"В каталоге Softline нашёл позиции по запросу «{query}»."]
    return {"reply": "\n".join([*lines, *(describe_card(card) for card in cards)]), "items": cards}


async def semantic_fallback(connection, message, history, dialogue=()):
    if not semantic_enabled():
        return None
    categories = await list_catalog_categories(connection, limit=16)
    intent = await interpret_locally(message, history, categories, dialogue)
    position = category_position(message)
    if position is not None:
        if category := category_by_position(position, dialogue, categories):
            return await show_category(connection, category)
        return {"reply": "Не смог определить этот пункт в предыдущем списке. Напишите название категории.", "items": []}
    matches = matching_categories(message, categories)
    if len(matches) == 1:
        return await show_category(connection, matches[0])
    if matches:
        return {
            "reply": "Нашёл несколько подходящих категорий. Какая вас интересует?\n"
                     + "\n".join(f"• {category}" for category in matches[:5]),
            "items": [],
        }
    if intent is None:
        return None
    if intent.action == "assortment":
        return show_categories(categories[:8])
    if intent.action == "category":
        return await show_category(connection, intent.subject)
    if intent.action == "knowledge":
        return await semantic_knowledge_reply(connection, message)
    if intent.action == "search":
        literal = set(category_tokens(" ".join([*history[-4:], message])))
        subject = intent.subject.strip().rstrip("?!.")
        words = re.findall(r"[^\W_]+", subject.casefold())
        terms = set(category_tokens(subject))
        concrete_words = set(words) - CATEGORY_FILLERS - GENERIC_SEARCH_WORDS
        if (concrete_words and not all(word.isdecimal() for word in concrete_words) and terms <= literal
                and not any(word in GENERIC_SEARCH_WORDS for word in words)
                and not PRICE_QUESTION.search(message)):
            return await search_products(connection, subject)
        return {"reply": "Уточните название или артикул товара, который нужно проверить.", "items": []}
    if intent.action == "clarify":
        prompt = {
            "reference": "Вы про другие категории или про другие товары в какой-то категории?",
            "product": "Какой товар вы имеете в виду? Можно указать название или артикул.",
            "category": "Из какой категории показать товары?",
        }.get(intent.subject, "Уточните, пожалуйста, что именно нужно узнать.")
        question = intent.question.strip()
        if (intent.subject != "reference" and question.endswith("?")
                and question.count("?") == 1 and len(question.splitlines()) == 1
                and not re.search(r"https?:|[₽%]|\d", question)):
            prompt = question
        return {"reply": prompt, "items": []}
    if intent.action == "greeting":
        return {"reply": "Здравствуйте! Могу помочь подобрать товар или ответить на вопрос о покупке.", "items": []}
    return None


async def reply_to_purchase_query(connection, message, history, dialogue=()):
    short_follow_up = SHORT_ASSORTMENT.fullmatch(message.rstrip("?!.,"))
    discussing_assortment = any(ASSORTMENT.search(turn) for turn in history)
    discussing_products = any(
        UNSPECIFIED_PRODUCTS.fullmatch(turn.strip().rstrip("?!.,")) for turn in history[-2:]
    )
    if ASSORTMENT.search(message) or (short_follow_up and discussing_assortment):
        categories = await list_catalog_categories(connection, limit=8 if short_follow_up else 5)
        return show_categories(categories)

    query = purchase_query(message)
    if (discussing_assortment or discussing_products) and not RECHECK.search(message):
        categories = await list_catalog_categories(connection)
        if category := category_mentioned(message, categories):
            return await show_category(connection, category)
    if not query and RECHECK.search(message):
        if history:
            query = purchase_query(normalize_question(history[-1]))
        if not query:
            return {
                "reply": "Какой товар перепроверить? Напишите его название или артикул.",
                "items": [],
            }
    if not query:
        if result := await semantic_fallback(connection, message, history, dialogue):
            return result
        return {
            "reply": "Я могу помочь с товарами, заказами, оплатой и доставкой магазина Softline.",
            "items": [],
        }
    return await search_products(connection, query)


def seat_count(text):
    match = SEATS.search(text)
    return re.sub(r"\s+", "", match[1]) if match else None


def turn_headcount(text):
    if count := seat_count(text):
        return count
    short = SHORT_HEADCOUNT.fullmatch(text.strip())
    return short[1] if short else None


def document_options(cards, invoice=False):
    eligible = [card for card in cards if catalog_price(card) is not None]
    label = "Счёт" if invoice else "КП"
    if not eligible:
        return {"reply": "Для документа нужна позиция с подтверждённой ценой. Какой товар вы выбрали?", "items": []}
    prompt = f"Выберите нужную лицензию и нажмите «{label}» под её карточкой."
    if len(eligible) == 1:
        prompt = f"Нажмите «{label}» под карточкой, чтобы оформить документ в PDF."
    return {"reply": "\n".join([prompt, *(describe_card(card) for card in eligible)]), "items": eligible}


async def available_mdaemon_packages(connection):
    cards = await search_catalog(connection, "MDaemon Messaging Server", limit=50)
    packages = []
    for card in cards:
        name = card["name"]
        capacity = seat_count(name)
        if (
            "mdaemon messaging server" in name.casefold() and capacity
            and card["attributes"].get("available") == "true"
        ):
            packages.append((int(capacity), card))
    return packages


async def list_mdaemon_package_sizes(connection):
    sizes = sorted({capacity for capacity, _ in await available_mdaemon_packages(connection)})
    if not sizes:
        return {"reply": "В каталоге не нашёл доступных пакетов MDaemon с указанным числом пользователей.", "items": []}
    return {
        "reply": "В каталоге есть пакеты MDaemon на " + ", ".join(map(str, sizes))
                 + " пользователей. Напишите нужное число, и я покажу предложения и цены.",
        "items": [],
    }


async def next_mdaemon_package(connection, count, renewal, variant):
    larger = [
        (capacity, card) for capacity, card in await available_mdaemon_packages(connection)
        if capacity > int(count) and catalog_price(card) is not None
        and (not variant or bool(RENEWAL.search(card["name"])) == renewal)
    ]
    if not larger:
        return None
    next_capacity = min(capacity for capacity, _ in larger)
    options = [describe_card(card) for capacity, card in larger if capacity == next_capacity]
    return {
        "reply": "\n".join([
            f"Отдельного пакета MDaemon на {count} пользователей в каталоге не нашёл.",
            f"Ближайший доступный пакет рассчитан на {next_capacity} пользователей.",
            *options,
            f"Если подходит пакет на {next_capacity} пользователей, напишите «на {next_capacity}».",
        ]),
        "items": [],
    }


def unconfirmed_price(product, count, wholesale=False, variant="", checked="каталог"):
    display_count = f"{int(count):,}".replace(",", " ")
    scope = f"{product} на {display_count} пользователей"
    request = "оптовая цена" if wholesale else "цена"
    customer_request = "оптовое предложение" if wholesale else "цену"
    specification = f", {variant}" if variant else ""
    return Handoff(
        f"{scope}{specification} — {request}.",
        f"Проверен источник: {checked}. Подтверждённую цену для этого объёма и условий установить не удалось.",
        f"Для {scope} нет подтверждённой цены. Передал менеджеру запрос на {customer_request}.",
    )


async def reply_about_card(connection, card, message, history=(), dialogue=()):
    message = normalize_question(message)
    if clarification := clarify_reference(message):
        return clarification
    if INVOICE_REQUEST.search(message):
        return document_options([card], invoice=True)
    if QUOTE_REQUEST.search(message):
        return document_options([card])
    if PRODUCT.search(message) and not PRODUCT.search(card["name"]):
        return await reply_to_message(connection, message, history, dialogue)
    if PRODUCT.search(card["name"]) and PACKAGE_SIZES.search(message) and not seat_count(message):
        return await list_mdaemon_package_sizes(connection)
    if ASSORTMENT.search(message) or (SHOPPING_VERB.search(message) and purchase_query(message)):
        return await reply_to_message(connection, message, history, dialogue)
    if SHORT_ASSORTMENT.fullmatch(message.rstrip("?!.,")) and any(
        ASSORTMENT.search(turn) for turn in history[-2:]
    ):
        return await reply_to_purchase_query(connection, message, history, dialogue)
    if SHORT_HEADCOUNT.fullmatch(message):
        if PRODUCT.search(card["name"]):
            return await reply_to_message(connection, message, [card["name"]], dialogue)
        return {"reply": "Вы хотите уточнить количество пользователей или число лицензий?", "items": []}
    count = seat_count(message)
    if PRICE_QUESTION.search(message) and (count or WHOLESALE.search(message)):
        if not count:
            return {"reply": "На сколько пользователей нужно оптовое предложение?", "items": []}
        if PRODUCT.search(card["name"]):
            selection = card["name"] if RENEWAL.search(card["name"]) else "Новая лицензия " + card["name"]
            return await reply_to_message(connection, message, [selection], dialogue)
        return unconfirmed_price(
            card["name"], count, bool(WHOLESALE.search(message)), checked="карточка выбранного товара"
        )
    store_card = await fetch_store_card(card)
    details = (
        delivery_details(card, store_card) if DELIVERY_QUESTION.search(message)
        else relevant_card_details(card, store_card, message)
    )
    if not details:
        if result := await semantic_fallback(connection, message, history, dialogue):
            return result
    lines = details or ["Не нашёл в данных товара подтверждённого ответа на этот вопрос."]
    url = card["fields"].get("url", [""])[0]
    if url:
        lines.append(f"Карточка: {url}")
    return {"reply": "\n".join(lines), "items": []}


async def reply_to_message(connection, message, history=(), dialogue=()):
    message = normalize_question(message)
    history = [normalize_question(turn) for turn in history]
    quote_requested = bool(QUOTE_REQUEST.search(message))
    invoice_requested = bool(INVOICE_REQUEST.search(message))
    if clarification := clarify_reference(message):
        return clarification
    if ASSORTMENT.search(message):
        return await reply_to_purchase_query(connection, message, history, dialogue)
    named_product = bool(PRODUCT.search(message))
    last_named_product = max(
        (index for index, previous in enumerate(history) if PRODUCT.search(previous)),
        default=-1,
    )
    if (named_product or last_named_product >= 0) and PACKAGE_SIZES.search(message) and not seat_count(message):
        return await list_mdaemon_package_sizes(connection)
    context = protection_context(message, history[last_named_product + 1:])
    product_delivery = bool(
        DELIVERY_QUESTION.search(message)
        and (named_product or (last_named_product >= 0 and not context))
    )
    if not (product_delivery or quote_requested or invoice_requested):
        sourced_answer = knowledge_reply(message)
        if sourced_answer:
            return sourced_answer
    if not named_product:
        if context:
            alternative = message if ALTERNATIVE.search(message) else None
            return await protection_reply(connection, context, describe_card, alternative=alternative)

    renewal = bool(RENEWAL.search(message))
    new_license = bool(
        NEW_LICENSE.search(message)
        or (last_named_product >= 0 and SHORT_NEW_LICENSE.fullmatch(message))
    )
    count = turn_headcount(message)
    has_product = named_product
    if (not has_product and (count or renewal or new_license or product_delivery or quote_requested or invoice_requested)) or (
        product_delivery and not count
    ):
        for previous in reversed(history):
            if not renewal and not new_license:
                renewal = bool(RENEWAL.search(previous))
                new_license = bool(NEW_LICENSE.search(previous) or SHORT_NEW_LICENSE.fullmatch(previous))
            if count is None:
                count = turn_headcount(previous)
            if PRODUCT.search(previous):
                has_product = True
                break
    if not has_product:
        if invoice_requested:
            return {"reply": "На какой товар нужен счёт? Укажите название или выберите карточку.", "items": []}
        if quote_requested:
            return {"reply": "На какой товар нужно КП? Укажите название или выберите карточку.", "items": []}
        if SHORT_HEADCOUNT.fullmatch(message):
            return {"reply": "Для какого продукта или задачи нужно это количество?", "items": []}
        return await reply_to_purchase_query(connection, message, history, dialogue)
    if not count:
        return {"reply": "На сколько пользователей нужна лицензия MDaemon?", "items": []}

    cards = await search_catalog(connection, f"MDaemon Messaging Server {count}", limit=50)
    items = [
        card for card in cards
        if seat_count(card["name"]) == count and "mdaemon messaging server" in card["name"].casefold()
    ]
    variant = "продление" if renewal else "новая лицензия" if new_license else ""
    if not items and not (product_delivery or WHOLESALE.search(message)):
        if alternative := await next_mdaemon_package(connection, count, renewal, variant):
            return alternative
    if PRICE_QUESTION.search(message):
        matching = [
            card for card in items
            if catalog_price(card) is not None
            and (not variant or bool(RENEWAL.search(card["name"])) == renewal)
        ]
        if not matching or WHOLESALE.search(message):
            return unconfirmed_price("MDaemon", count, bool(WHOLESALE.search(message)), variant)
        items = matching

    if not items:
        display_count = f"{int(count):,}".replace(",", " ")
        return {
            "reply": f"В каталоге не нашёл подтверждённую лицензию MDaemon на {display_count} пользователей.",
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

    if quote_requested or invoice_requested:
        return document_options(items, invoice=invoice_requested)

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
