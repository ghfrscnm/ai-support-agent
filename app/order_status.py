"""Answer order-status requests using synthetic demo records."""

import re
from uuid import uuid4


KEY_STATUS = re.compile(
    r"\bгде\s+(?:(?:мой|моя|наш|наша)\s+)?ключ\w*\b|"
    r"\bгде\s+(?:моя|наша)\s+лицензи\w*\b|"
    r"\b(?:когда\s+(?:прид[её]т|пришл[юеё]т|отправят)|"
    r"не\s+(?:приш[её]л\w*|получил\w*|вижу)|статус)\b.{0,45}"
    r"\b(?:ключ\w*|лицензи\w*)\b|"
    r"\b(?:ключ\w*|лицензи\w*)\b.{0,40}\b(?:не\s+приш\w*|не\s+получ\w*|уже\s+отправ\w*)\b|"
    r"\b(?:статус\s+моего\s+заказа|где\s+мой\s+заказ)\b",
    re.IGNORECASE,
)
DEMO_ORDER = re.compile(r"(?<![\w-])DEMO[-\s]?([0-9a-f]{12}|\d{4})(?![\w-])", re.IGNORECASE)
ORDER_NUMBER = re.compile(r"\bзаказ\w*\s*(?:№|#|номер)?\s*\d{4,14}\b", re.IGNORECASE)
NUMBER_REPLY = re.compile(r"\s*(?:(?:заказ\w*|номер)\s*)?[№#]?\s*\d{4,14}[.!?]?\s*", re.IGNORECASE)
async def order_status_reply(connection, message, history):
    seeking_status = bool(KEY_STATUS.search(message))
    after_status_question = bool(history and KEY_STATUS.search(history[-1]))
    demo_number = DEMO_ORDER.search(message)
    if not seeking_status and not demo_number and not (after_status_question and NUMBER_REPLY.fullmatch(message)):
        return None

    if demo_number:
        number = f"DEMO-{demo_number[1].upper()}"
        order = await connection.fetchrow("SELECT license_key FROM demo_orders WHERE number = $1", number)
        if order:
            key = order["license_key"]
            if key:
                reply = f"Тестовый заказ {number}. Ключ выдан: {key}."
            else:
                reply = f"Тестовый заказ {number}. Ключ ещё не выдан. Заказ в обработке."
            return {"reply": reply, "items": []}
    if demo_number or ORDER_NUMBER.search(message) or (after_status_question and NUMBER_REPLY.fullmatch(message)):
        reply = (
            "Статус по этому номеру на демостенде не подтверждён. "
            "Могу подключить менеджера. Напишите «позови менеджера»."
        )
    else:
        reply = "Напишите номер заказа. На демостенде можно проверить тестовый заказ DEMO-1001 или DEMO-1002."
        if re.search(r"\b(?:ключ\w*|лицензи\w*)\b", message, re.IGNORECASE):
            reply = "Проверьте почту, указанную при заказе, и папку «Спам». " + reply
    return {"reply": reply, "items": []}


async def create_demo_order(connection):
    number = f"DEMO-{uuid4().hex[:12].upper()}"
    await connection.execute("INSERT INTO demo_orders (number) VALUES ($1)", number)
    return number


async def issue_demo_key(connection, number, visible_from):
    return await connection.fetchval("""
        UPDATE demo_orders SET issued_at = COALESCE(issued_at, now()),
                               license_key = COALESCE(license_key, $2)
        WHERE number = $1 AND ($3::timestamptz IS NULL OR created_at >= $3)
        RETURNING license_key
    """, number, f"TEST-{uuid4().hex.upper()}", visible_from)
