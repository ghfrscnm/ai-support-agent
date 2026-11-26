"""Rules for the mail and file protection consultation."""

import re

from .catalog import search_catalog


PROTECTION = re.compile(r"защит\w*|антивирус\w*", re.IGNORECASE)
MAIL = re.compile(r"почт\w*|exchange|microsoft 365", re.IGNORECASE)
FILES = re.compile(r"файл\w*|хранилищ\w*", re.IGNORECASE)
USERS = re.compile(r"\b([1-9]\d{0,5})\s*(?:сотрудник\w*|пользовател\w*)", re.IGNORECASE)
HEADCOUNT = re.compile(r"[1-9]\d{0,5}")
DEPLOYMENT = re.compile(r"linux|ubuntu|debian|centos|windows|exchange|облак\w*|microsoft 365", re.IGNORECASE)


def is_protection_request(message):
    return bool(PROTECTION.search(message) and (MAIL.search(message) or FILES.search(message)))


def protection_context(message, history):
    if is_protection_request(message):
        return message
    if not (
        DEPLOYMENT.search(message) or USERS.search(message) or HEADCOUNT.fullmatch(message.strip())
        or MAIL.search(message) or FILES.search(message)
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


async def protection_reply(connection, context, describe_card):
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
    if items:
        lines.append("Перед заказом уточните число почтовых адресов и версию серверов. Цены указаны по карточкам.")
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
