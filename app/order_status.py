"""Answer order-status requests using synthetic demo records."""

import re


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
DEMO_ORDER = re.compile(r"(?<![\w-])DEMO[-\s]?(\d{4})(?![\w-])", re.IGNORECASE)
ORDER_NUMBER = re.compile(r"\bзаказ\w*\s*(?:№|#|номер)?\s*\d{4,14}\b", re.IGNORECASE)
NUMBER_REPLY = re.compile(r"\s*(?:(?:заказ\w*|номер)\s*)?[№#]?\s*\d{4,14}[.!?]?\s*", re.IGNORECASE)
DEMO_STATUSES = {
    "1001": "Ключ отправлен на электронную почту, указанную при оформлении. Проверьте также папку «Спам».",
    "1002": "Ключ ещё не отправлен. Поставка в обработке. Подтверждённой даты отправки пока нет.",
}


def order_status_reply(message, history):
    seeking_status = bool(KEY_STATUS.search(message))
    after_status_question = bool(history and KEY_STATUS.search(history[-1]))
    demo_number = DEMO_ORDER.search(message)
    if not seeking_status and not (after_status_question and (demo_number or NUMBER_REPLY.fullmatch(message))):
        return None

    if demo_number and demo_number[1] in DEMO_STATUSES:
        number = demo_number[1]
        reply = f"Статус тестового заказа DEMO-{number}. {DEMO_STATUSES[number]}"
    elif demo_number or ORDER_NUMBER.search(message) or (after_status_question and NUMBER_REPLY.fullmatch(message)):
        reply = (
            "Статус по этому номеру на демостенде не подтверждён. "
            "Могу подключить менеджера. Напишите «позови менеджера»."
        )
    else:
        reply = "Напишите номер заказа. На демостенде можно проверить тестовый заказ DEMO-1001 или DEMO-1002."
        if re.search(r"\b(?:ключ\w*|лицензи\w*)\b", message, re.IGNORECASE):
            reply = "Проверьте почту, указанную при заказе, и папку «Спам». " + reply
    return {"reply": reply, "items": []}
