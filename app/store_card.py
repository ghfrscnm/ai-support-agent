"""Read public product data from the storefront for a catalog offer."""

from dataclasses import dataclass
from html.parser import HTMLParser
import json
import re
from urllib.parse import urlsplit

import httpx


@dataclass
class StoreCard:
    specs: dict[str, str]
    delivery: dict[str, str]
    description: str = ""


class StoreCardParser(HTMLParser):
    targets = {
        "b-product-specs__label": ("specs", "label"),
        "b-product-specs__value": ("specs", "value"),
        "b-delivery-details-table__title": ("delivery", "label"),
        "b-delivery-details-table__value": ("delivery", "value"),
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.card = StoreCard({}, {})
        self.labels = {}
        self.capture = None
        self.text = []
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if self.capture:
            if tag == self.capture[0]:
                self.depth += 1
            return
        attributes = dict(attrs)
        if tag == "script" and attributes.get("type") == "application/ld+json":
            self.capture = (tag, "structured", "value")
            self.depth = 1
            self.text = []
            return
        for name in (attributes.get("class") or "").split():
            if name in self.targets:
                self.capture = (tag, *self.targets[name])
                self.depth = 1
                self.text = []
                break

    def handle_data(self, data):
        if self.capture:
            self.text.append(data)

    def handle_endtag(self, tag):
        if not self.capture or tag != self.capture[0]:
            return
        self.depth -= 1
        if self.depth:
            return
        _, section, kind = self.capture
        self.capture = None
        if section == "structured":
            try:
                product = json.loads("".join(self.text))
            except ValueError:
                return
            if isinstance(product, dict) and product.get("@type") == "Product":
                description = product.get("description")
                if isinstance(description, str):
                    self.card.description = " ".join(description.split())
            return
        text = " ".join(" ".join(self.text).split()).strip(": ")
        if kind == "label":
            self.labels[section] = text.casefold()
        elif label := self.labels.pop(section, ""):
            if text:
                getattr(self.card, section).setdefault(label, text)


async def fetch_store_card(card):
    url = card["fields"].get("url", [""])[0]
    try:
        target = urlsplit(url)
        if (
            target.scheme != "https" or target.hostname != "store.softline.ru"
            or target.username or target.password or target.port not in (None, 443)
        ):
            return None
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                if "text/html" not in response.headers.get("content-type", "").lower():
                    return None
                html = bytearray()
                async for chunk in response.aiter_bytes():
                    html.extend(chunk)
                    if len(html) > 4_000_000:
                        return None
                parser = StoreCardParser()
                parser.feed(html.decode(response.encoding or "utf-8", errors="replace"))
                parser.close()
                result = parser.card
    except (httpx.HTTPError, ValueError, LookupError):
        return None
    return result if result.delivery or result.specs or result.description else None


def delivery_details(card, store_card=None):
    params = {
        field["attributes"].get("name", "").casefold(): field["value"]
        for field in card["fields"].get("param", [])
        if field["value"] and field["value"].casefold() != "другое или отсутствует"
    }
    delivery = store_card.delivery if store_card else {}
    method = delivery.get("способ доставки") or params.get("способ доставки") or params.get("тип поставки")
    deadline = delivery.get("срок доставки") or params.get("срок доставки") or params.get("срок поставки")
    details = [f"Доставка: {method}"] if method else []
    details.append(f"Срок доставки: {deadline}" if deadline else "Срок доставки по карточке не удалось подтвердить")
    return details


QUESTION_FIELDS = (
    (r"платформ|windows|linux|совместим|операционн\w+\s+систем",
     ("платформ", "совместим", "операционная система")),
    (r"системн\w*\s+требован|процессор|памят|озу|cpu", ("требования по", "операционная система")),
    (r"лиценз|подписк|срок\s+действ", ("тип лицензии", "версия", "модель лицензирования", "срок действия")),
    (r"пользовател|сотрудник|устройств", ("пользовател", "устройств", "узлов")),
    (r"налич|доступ|купить", ("тип клиента", "тип организации", "минимальная покупка")),
)


def relevant_card_details(card, store_card, question):
    fields = card["fields"]
    specs = {
        param["attributes"].get("name", "").casefold(): param["value"]
        for param in fields.get("param", [])
        if param["value"] and param["value"].casefold() != "другое или отсутствует"
    }
    if store_card:
        specs.update(store_card.specs)
    wanted = [
        label for pattern, labels in QUESTION_FIELDS
        if re.search(pattern, question, re.IGNORECASE) for label in labels
    ]
    normalized_question = question.casefold()
    all_specs = "характеристик" in normalized_question
    details = [
        f"{name.capitalize()}: {value}" for name, value in specs.items()
        if all_specs or (name and name in normalized_question) or any(label in name for label in wanted)
    ]
    if re.search(r"цен|стоит|стоимост", question, re.IGNORECASE):
        price = fields.get("price", [""])[0]
        currency = fields.get("currencyId", [""])[0]
        if price and price not in {"0", "0.00"}:
            details.insert(0, f"Цена по каталогу: {price} {'₽' if currency in {'RUR', 'RUB'} else currency}".strip())
    if re.search(r"налич|доступ|купить", question, re.IGNORECASE):
        available = card["attributes"].get("available")
        if available in {"true", "false"}:
            details.insert(0, "Доступен по каталогу" if available == "true" else "Недоступен по каталогу")
    if not details and re.search(r"описан|что это|для чего|возможност", question, re.IGNORECASE):
        if store_card and store_card.description:
            excerpt = store_card.description[:600]
            details.append(excerpt if len(excerpt) == len(store_card.description) else excerpt.rsplit(" ", 1)[0] + "…")
    return details
