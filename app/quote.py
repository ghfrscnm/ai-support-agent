"""Build a draft quote using a selected, currently available catalog offer."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def catalog_price(card):
    fields = card["fields"]
    if card["attributes"].get("available") != "true":
        return None
    if fields.get("currencyId", [""])[0] not in {"RUB", "RUR"}:
        return None
    try:
        amount = Decimal(fields.get("price", [""])[0])
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount <= 0:
        return None
    return amount


def delivery_details(card):
    details = []
    deadline_known = False
    for field in card["fields"].get("param", []):
        name = field["attributes"].get("name", "").casefold()
        value = field["value"]
        if name in {"способ доставки", "тип поставки", "срок поставки", "срок доставки"}:
            if value and value.casefold() != "другое или отсутствует":
                details.append(f"{field['attributes']['name']}: {value}")
                deadline_known |= name in {"срок поставки", "срок доставки"}
    if not deadline_known:
        details.append("Срок поставки: уточняется")
    return details


def register_quote_fonts():
    if "QuoteRegular" in pdfmetrics.getRegisteredFontNames():
        return
    linux_fonts = Path("/usr/share/fonts/truetype/dejavu")
    if (linux_fonts / "DejaVuSans.ttf").is_file():
        regular, bold = linux_fonts / "DejaVuSans.ttf", linux_fonts / "DejaVuSans-Bold.ttf"
    else:
        windows_fonts = Path("C:/Windows/Fonts")
        regular, bold = windows_fonts / "arial.ttf", windows_fonts / "arialbd.ttf"
    pdfmetrics.registerFont(TTFont("QuoteBold", str(bold)))
    pdfmetrics.registerFont(TTFont("QuoteRegular", str(regular)))


def make_quote_pdf(card, company, price):
    register_quote_fonts()
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=42, rightMargin=42, topMargin=42, bottomMargin=42,
        title="Черновик коммерческого предложения",
    )
    body = ParagraphStyle("Body", fontName="QuoteRegular", fontSize=10, leading=15, textColor=colors.HexColor("#182538"))
    heading = ParagraphStyle("Title", parent=body, fontName="QuoteBold", fontSize=20, leading=24)
    small = ParagraphStyle("Small", parent=body, fontSize=8.5, leading=12)
    label = ParagraphStyle("Label", parent=small, fontName="QuoteBold")
    numeric = ParagraphStyle("Numeric", parent=small, alignment=TA_RIGHT)

    def paragraph(text, style=body):
        return Paragraph(escape(text), style)

    fields = card["fields"]
    sku = fields.get("vendorCode", [""])[0] or card["offer_id"]
    price_text = f"{price:,.2f}".replace(",", " ").replace(".", ",")
    date = datetime.now(timezone(timedelta(hours=5))).strftime("%d.%m.%Y")
    table = Table(
        [
            [paragraph(text, label) for text in ("Артикул", "Наименование", "Кол-во", "Цена, ₽", "Сумма, ₽", "НДС, ₽")],
            [
                paragraph(sku, small), paragraph(card["name"], small), paragraph("1", numeric),
                paragraph(price_text, numeric), paragraph(price_text, numeric), paragraph("Уточняется", small),
            ],
        ],
        colWidths=[61, 191, 46, 66, 67, 68],
        repeatRows=1,
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e9eef6")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LINEBELOW", (0, 0), (-1, -1), .5, colors.HexColor("#d4dce8")),
    ]))
    story = [
        paragraph("Коммерческое предложение", heading),
        Spacer(1, 10),
        paragraph("Черновик для согласования", label),
        paragraph("По данным каталога Softline"),
        paragraph(f"Дата: {date}"),
        paragraph(f"Заказчик: {company.strip() or 'уточняется'}"),
        Spacer(1, 14),
        table,
        Spacer(1, 12),
        paragraph(f"Итого по цене каталога: {price_text} ₽"),
        paragraph("НДС, условия оплаты и срок действия предложения уточняются."),
    ]
    story.extend(paragraph(detail) for detail in delivery_details(card))
    source = fields.get("url", [""])[0]
    if source:
        story.extend([Spacer(1, 12), paragraph(f"Карточка товара: {source}", small)])
    document.build(story)
    return buffer.getvalue()
