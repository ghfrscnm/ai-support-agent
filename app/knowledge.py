"""Source-backed Softline Store answers for common purchase questions."""

import re


DELIVERY_PAGE = "https://store.softline.ru/delivery_info/"
STOREFRONT = "https://store.softline.ru/"
DELIVERY_QUESTION = re.compile(
    r"доставк\w*|доставл\w*|доставят|самовывоз|"
    r"(?:получ|при[дй]ёт|присыл|отправ).{0,36}(?:ключ|лицензи)|"
    r"(?:лицензи|ключ).{0,36}(?:получ|при[дй]ёт|присыл)",
    re.IGNORECASE,
)

ARTICLES = (
    (
        re.compile(r"(?:как|где).{0,30}(?:получ|выстав|сформир|скача).{0,25}сч[её]т", re.IGNORECASE),
        "В Softline Store счёт на оплату можно сформировать в корзине. "
        "При необходимости можно обратиться к менеджеру магазина.",
        STOREFRONT,
    ),
    (
        re.compile(r"(?:как|чем|способ\w*).{0,40}(?:плат|оплат)|(?:банковск\w+\s+(?:оплат|перевод)|оплат\w*\s+заказ)", re.IGNORECASE),
        "В Softline Store юрлица и ИП могут оплатить заказ банковским платежом. "
        "Магазин также указывает оплату банковской картой. СБП, цифровой рубль и SberPay указаны для физлиц.",
        DELIVERY_PAGE,
    ),
    (
        re.compile(r"(?:где|как).{0,40}(?:статус\w*\s+заказ|отследить\s+заказ)|статус\s+(?:моего\s+)?заказа", re.IGNORECASE),
        "Статус заказа можно посмотреть в личном кабинете Softline. "
        "Ссылка на личный кабинет есть в письме о заказе.",
        DELIVERY_PAGE,
    ),
    (
        re.compile(r"самовывоз|курьер\w*|(?:физическ\w*|коробочн\w*)\s+\w*достав", re.IGNORECASE),
        "Для товаров с физической поставкой магазин указывает доставку курьером и самовывоз. "
        "Доступность способа и сроки проверяйте для конкретной позиции.",
        DELIVERY_PAGE,
    ),
    (
        DELIVERY_QUESTION,
        "Электронную лицензию Softline отправляет на адрес электронной почты заказчика. "
        "Магазин указывает общий диапазон от 5 минут до 30 рабочих дней. "
        "Срок для конкретной позиции смотрите в карточке товара.",
        DELIVERY_PAGE,
    ),
)


def knowledge_reply(message):
    for pattern, content, url in ARTICLES:
        if pattern.search(message):
            return {"reply": f"{content}\nПодробнее в Softline: {url}", "items": []}
    return None
