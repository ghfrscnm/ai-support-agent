"""Rules for the mail and file protection consultation."""

import re

from .catalog import search_catalog


PROTECTION = re.compile(r"защит\w*|антивирус\w*", re.IGNORECASE)
MAIL = re.compile(r"почт\w*|exchange|microsoft 365", re.IGNORECASE)
FILES = re.compile(r"файл\w*|хранилищ\w*", re.IGNORECASE)
USERS = re.compile(r"\b([1-9]\d{0,5})\s*(?:сотрудник\w*|пользовател\w*)", re.IGNORECASE)
HEADCOUNT = re.compile(r"[1-9]\d{0,5}")
DEPLOYMENT = re.compile(r"linux|ubuntu|debian|centos|windows|exchange|облак\w*|microsoft 365", re.IGNORECASE)
ALTERNATIVE = re.compile(r"\b(?:аналог\w*|альтернатив\w*|замен\w*|импортозамещ\w*)\b", re.IGNORECASE)
RUSSIAN = re.compile(r"\b(?:российск\w*|отечественн\w*|импортозамещ\w*)\b", re.IGNORECASE)


def is_protection_request(message):
    return bool(PROTECTION.search(message) and (MAIL.search(message) or FILES.search(message)))


def protection_context(message, history):
    if is_protection_request(message):
        return message
    if not (
        DEPLOYMENT.search(message) or USERS.search(message) or HEADCOUNT.fullmatch(message.strip())
        or MAIL.search(message) or FILES.search(message) or ALTERNATIVE.search(message)
    ):
        return None
    for index in range(len(history) - 1, -1, -1):
        if is_protection_request(history[index]):
            turns = [
                f"{turn.strip()} сотрудников" if HEADCOUNT.fullmatch(turn.strip()) else turn
                for turn in [*history[index:], message]
            ]
            return "\n".join(turns)
    return None


def find_platform(context, service):
    for line in reversed(context.splitlines()):
        for clause in re.split(r"[,;.]|\s+(?:а|и)\s+(?=(?:почт|файл|хранилищ))", line, flags=re.IGNORECASE):
            if service.search(clause):
                platform = DEPLOYMENT.search(clause)
                if platform:
                    return platform.group().casefold()
    return None


async def protection_reply(connection, context, describe_card, *, alternative=None):
    mail = bool(MAIL.search(context))
    files = bool(FILES.search(context))
    mail_platform = find_platform(context, MAIL) if mail else None
    file_platform = find_platform(context, FILES) if files else None
    counts = list(USERS.finditer(context))
    questions = []
    if not counts:
        questions.append("Сколько сотрудников будут пользоваться почтой или файлами?")
    if mail and not mail_platform:
        questions.append("Где работает почта — на Linux, Windows/Exchange или в облаке?")
    if files and not file_platform:
        questions.append("Где хранятся файлы — на Windows-сервере, Linux или в облаке?")
    if questions:
        return {"reply": "\n".join(questions), "items": []}

    count = int(counts[-1][1])
    items = []
    lines = [f"Подбор для {count} сотрудников по данным каталога."]
    if mail:
        if mail_platform in {"linux", "ubuntu", "debian", "centos"}:
            cards = await search_catalog(
                connection, "Kaspersky Security почтовых серверов базовая 1 год", limit=15
            )
            card = find_card(cards, "kaspersky security для почтовых серверов", mail_platform)
            if card:
                items.append(card)
                lines.append("Почта. Лицензия для почтового сервера считается по числу почтовых адресов. " + describe_card(card))
            else:
                lines.append("Почта. Не нашёл доступную базовую лицензию для указанной платформы.")
        else:
            lines.append("Почта. Для указанной платформы совместимость по найденным карточкам не подтверждена.")
    if files:
        if file_platform == "windows":
            cards = await search_catalog(
                connection, "Kaspersky Security систем хранения базовая 1 год", limit=50
            )
            card = find_card(cards, "kaspersky security для систем хранения данных", "windows", count)
            if card:
                items.append(card)
                lines.append("Файлы. Карточка для Windows включает подходящий диапазон пользователей. " + describe_card(card))
            else:
                lines.append("Файлы. Не нашёл доступную лицензию с подтверждённым диапазоном пользователей.")
        else:
            lines.append("Файлы. Для указанной платформы совместимость по найденным карточкам не подтверждена.")
    if alternative:
        services = []
        if mail:
            services.append(("Защита почты", "почтовых серверов", mail_platform))
        if files:
            services.append(("Защита файлов", "систем хранения", file_platform))
        excluded = {card["fields"].get("vendor", [""])[0] for card in items} - {""}
        return await protection_alternatives(
            connection, services, count, bool(RUSSIAN.search(alternative)), excluded, describe_card,
        )
    if items:
        lines.append("Перед заказом уточните число почтовых адресов и версию серверов. Цены указаны по карточкам.")
    return {"reply": "\n".join(lines), "items": items}


async def protection_alternatives(connection, services, count, russian, excluded, describe_card):
    lines = [f"Проверил {'российские альтернативы' if russian else 'альтернативы'} для {count} сотрудников."]
    items = []
    for label, subject, platform in services:
        queries = (f"защита {subject}", f"антивирус {subject}", f"security {subject}")
        match = None
        for query in queries:
            cards = await search_catalog(connection, query, limit=50)
            for card in cards:
                fields = card["fields"]
                if card["attributes"].get("available") != "true" or fields.get("vendor", [""])[0] in excluded:
                    continue
                if not re.search(rf"\b(?:защит\w*|антивирус\w*|security)\b.*{subject}", card["name"], re.IGNORECASE):
                    continue
                params = {}
                for param in fields.get("param", []):
                    if isinstance(param, dict):
                        key = param.get("attributes", {}).get("name", "").strip().casefold()
                        params.setdefault(key, []).append(param.get("value", "").strip().casefold())
                origin = params.get("страна разработки", []) + params.get("страна производителя", [])
                platforms = {
                    value.strip()
                    for field in ("платформа", "операционная система")
                    for entry in params.get(field, [])
                    for value in re.split(r"[,;/]", entry)
                }
                seats = params.get("количество пользователей", []) + params.get("к-во пользователей", [])
                if russian and not any(value in {"россия", "рф", "российская федерация"} for value in origin):
                    continue
                if platform not in platforms:
                    continue
                if str(count) not in seats:
                    continue
                match = card
                break
            if match:
                break
        if match:
            items.append(match)
            lines.append(f"{label} ({platform}): {describe_card(match)}")
        else:
            lines.append(f"{label} ({platform}): в найденных карточках не удалось подтвердить подходящий вариант.")
    if len(items) < len(services):
        lines.append("Могу подключить менеджера для проверки. Напишите «позови менеджера».")
    return {"reply": "\n".join(lines), "items": items}


def find_card(cards, title, platform, count=None):
    for card in cards:
        if card["attributes"].get("available") != "true":
            continue
        name = card["name"].casefold()
        if not name.startswith(title) or "базовая лицензия на 1 год" not in name:
            continue
        description = card["fields"].get("description", [""])[0].casefold()
        if platform == "linux":
            compatible = any(name in description for name in ("linux", "centos", "debian", "ubuntu"))
        else:
            compatible = platform in description
        if not compatible:
            continue
        if count is not None:
            bounds = re.search(r"к-во пользователей от (\d+) до (\d+)", description)
            if not bounds or not int(bounds[1]) <= count <= int(bounds[2]):
                continue
        return card
    return None
