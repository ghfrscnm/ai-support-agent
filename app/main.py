from contextlib import asynccontextmanager
import os
from pathlib import Path
from secrets import compare_digest
from typing import Annotated
from uuid import UUID, uuid4

import asyncpg
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field

from .catalog import connect_catalog, get_catalog_offer, search_catalog
from .catalog_reasoning import COMPARISON, answer_catalog_question, evidence_question
from .chat import (
    ASSORTMENT, INVOICE_REQUEST, NEW_LICENSE, PRICE_QUESTION, PRODUCT, QUOTE_REQUEST, WHOLESALE,
    normalize_question, purchase_query, reply_about_card, reply_to_message, turn_headcount,
)
from .escalation import (
    Handoff, answer_escalation, append_to_manager_chat, create_escalation, customer_status, manager_queue, mentions_discount,
    requested_discount, requests_manager,
)
from .invoices import (
    InvoiceRequestConflict, ManagerConversationMissing, existing_invoice, invoice_fingerprint, save_invoice,
)
from .order_status import create_demo_order, issue_demo_key, order_status_reply
from .quote import catalog_price, make_quote_pdf
from .reviewer_access import COOKIE_NAME, reviewer_session, reviewer_visibility_start, valid_reviewer_session
from .semantic_router import DialogueTurn
from .store_card import fetch_store_card

app = FastAPI(title="AI Support Agent")
app_dir = Path(__file__).parent
templates = Environment(loader=FileSystemLoader(app_dir), autoescape=select_autoescape(("html",)))
app.mount("/static", StaticFiles(directory=app_dir / "static"), name="static")
manager_auth = HTTPBasic(auto_error=False)


def require_manager(
    request: Request,
    credentials: Annotated[HTTPBasicCredentials | None, Depends(manager_auth)],
):
    if credentials is not None:
        for prefix in ("MANAGER", "REVIEWER"):
            username = os.environ.get(f"{prefix}_USERNAME", "")
            password = os.environ.get(f"{prefix}_PASSWORD", "")
            user_matches = compare_digest(credentials.username.encode(), username.encode())
            password_matches = compare_digest(credentials.password.encode(), password.encode())
            if username and password and user_matches and password_matches:
                return prefix.casefold()
    if valid_reviewer_session(request.cookies.get(COOKIE_NAME)):
        return "reviewer"
    raise HTTPException(
        status_code=401, detail="Manager authentication required",
        headers={"WWW-Authenticate": "Basic"},
    )


def manager_visibility(role: Annotated[str, Depends(require_manager)]):
    try:
        return reviewer_visibility_start(role)
    except ValueError:
        raise HTTPException(status_code=503, detail="Reviewer data scope is unavailable") from None

@app.get("/")
def root():
    return {"status": "ok", "service": "ai-support-agent"}

@app.get("/health")
def health():
    return {"status": "healthy"}


@app.get("/chat", include_in_schema=False)
def chat_page():
    return HTMLResponse(
        templates.get_template("chat.html").render(title="Подбор лицензий"),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/terms", include_in_schema=False)
def demo_terms_page():
    return HTMLResponse(templates.get_template("demo-terms.html").render())


@app.get("/review", include_in_schema=False)
def reviewer_link_page():
    return HTMLResponse(
        templates.get_template("review.html").render(),
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


class ReviewerLink(BaseModel):
    token: str = Field(pattern=r"^[0-9a-f]{64}$")


@app.post("/review", include_in_schema=False)
def open_reviewer_session(link: ReviewerLink):
    session = reviewer_session(link.token)
    if session is None:
        raise HTTPException(status_code=403, detail="Reviewer link is invalid or expired")
    value, seconds = session
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.set_cookie(
        COOKIE_NAME, value, max_age=seconds, path="/", secure=True, httponly=True, samesite="strict",
    )
    return response


@asynccontextmanager
async def catalog_connection():
    try:
        connection = await connect_catalog()
        try:
            yield connection
        finally:
            await connection.close()
    except (asyncpg.UndefinedTableError, asyncpg.PostgresConnectionError, OSError, RuntimeError):
        raise HTTPException(status_code=503, detail="Catalog is unavailable") from None


@app.get("/catalog/search")
async def catalog_search(
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=10, ge=1, le=50),
):
    async with catalog_connection() as connection:
        return {"items": await search_catalog(connection, q, limit)}


class ChatMessage(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[Annotated[str, Field(max_length=2000)]] = Field(
        default_factory=list, max_length=6
    )
    request_id: UUID | None = None
    offer_id: str | None = Field(default=None, min_length=1, max_length=100)
    dialogue: list[DialogueTurn] = Field(default_factory=list, max_length=12)
    manager_token: UUID | None = None


class ManagerReply(BaseModel):
    reply: str = Field(min_length=1, max_length=4000)


class EscalationLookup(BaseModel):
    token: UUID


class QuoteRequest(BaseModel):
    offer_id: str = Field(min_length=1, max_length=100)
    company: str = Field(default="", max_length=200)


class InvoiceRequest(BaseModel):
    offer_id: str = Field(min_length=1, max_length=100)
    company: str = Field(min_length=1, max_length=200)
    inn: str = Field(pattern=r"^(?:[0-9]{10}|[0-9]{12})$")
    request_id: UUID | None = None
    manager_token: UUID | None = None


async def payable_offer(offer_id):
    async with catalog_connection() as connection:
        card = await get_catalog_offer(connection, offer_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Offer not found")
    price = catalog_price(card)
    if price is None:
        raise HTTPException(status_code=409, detail="Offer price or availability is unconfirmed")
    return card, price


@app.post("/quotes")
async def create_quote(request: QuoteRequest):
    card, price = await payable_offer(request.offer_id)
    store_card = await fetch_store_card(card)
    pdf = await run_in_threadpool(make_quote_pdf, card, request.company, price, store_card)
    return Response(
        pdf, media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="quote.pdf"', "Cache-Control": "no-store"},
    )


@app.get("/invoice-preview", response_class=HTMLResponse, include_in_schema=False)
async def invoice_preview(offer_id: str = Query(min_length=1, max_length=100)):
    card, price = await payable_offer(offer_id)
    return HTMLResponse(
        templates.get_template("invoice-preview.html").render(name=card["name"], price=f"{price:,.2f}".replace(",", " ").replace(".", ",")),
        headers={"Cache-Control": "no-store"},
    )


@app.post("/invoices")
async def create_invoice(request: InvoiceRequest):
    if not request.company.strip():
        raise HTTPException(status_code=422, detail="Payer name is required")
    invoice_id = request.request_id or uuid4()
    fingerprint = invoice_fingerprint(request.offer_id, request.company.strip(), request.inn, request.manager_token)
    try:
        async with catalog_connection() as connection:
            pdf = await existing_invoice(connection, invoice_id, fingerprint)
        if pdf is None:
            card, price = await payable_offer(request.offer_id)
            store_card = await fetch_store_card(card)
            pdf = await run_in_threadpool(
                make_quote_pdf, card, request.company, price, store_card, payer_inn=request.inn,
            )
            async with catalog_connection() as connection:
                pdf = await save_invoice(connection, invoice_id, fingerprint, pdf, card, request.manager_token)
    except InvoiceRequestConflict:
        raise HTTPException(status_code=409, detail="Invoice request identifier has already been used") from None
    except ManagerConversationMissing:
        raise HTTPException(status_code=404, detail="Manager conversation not found") from None
    return invoice_pdf_response(pdf)


def invoice_pdf_response(pdf):
    return Response(
        pdf, media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="invoice.pdf"', "Cache-Control": "no-store"},
    )


@app.post("/chat")
async def chat(request: ChatMessage):
    async with catalog_connection() as connection:
        if request.manager_token:
            if not await append_to_manager_chat(connection, request.manager_token, request.request_id, request.message):
                raise HTTPException(status_code=404, detail="Manager conversation not found")
            return {"reply": None, "items": []}
        decision = await decide_chat_response(connection, request)
        if not isinstance(decision, Handoff):
            return decision
        token = request.request_id or uuid4()
        await create_escalation(connection, token, request.message, request.history, decision)
        return {
            "reply": decision.reply + " Ответ менеджера появится в этом чате.",
            "items": [],
            "escalation_token": token,
            "manager_mode": decision.takeover,
        }


async def decide_chat_response(connection, request):
    discount = requested_discount(request.message)
    if discount is not None and discount > 5:
        return Handoff(
            f"Клиент запросил скидку {discount.normalize():f}%.",
            "Запрошенная скидка превышает 5%.",
            "Передал запрос по скидке менеджеру.",
        )
    if requests_manager(request.message):
        return Handoff(
            "Клиент просит связаться с менеджером.",
            "Клиент явно попросил подключить сотрудника.",
            "Позвал менеджера.",
            takeover=True,
        )
    if discount is not None:
        return {
            "reply": "Скидку можно применить после проверки условий клиента. Пока она не подтверждена.",
            "items": [],
        }
    if mentions_discount(request.message):
        return {
            "reply": "Подтверждённого размера скидки у меня нет. "
                     "Если хотите запросить конкретную скидку, напишите процент.",
            "items": [],
        }
    if not request.offer_id:
        if order_reply := await order_status_reply(connection, request.message, request.history):
            return order_reply
    card = None
    if request.offer_id:
        card = await get_catalog_offer(connection, request.offer_id)
        if card is None:
            raise HTTPException(status_code=404, detail="Offer not found")
    question = normalize_question(request.message)
    capacity = turn_headcount(question)
    protected_commercial_flow = (
        QUOTE_REQUEST.search(question) or INVOICE_REQUEST.search(question)
        or WHOLESALE.search(question)
        or (PRICE_QUESTION.search(question) and capacity and not COMPARISON.search(question))
    )
    if not protected_commercial_flow:
        family = referenced_product(question, request.history) if card is None else None
        if result := await answer_catalog_question(
            connection, question, request.history, request.dialogue, family=family, selected=card,
            capacity=capacity if COMPARISON.search(question) else None,
        ):
            return result
    if card is not None:
        return await reply_about_card(connection, card, request.message, request.history, request.dialogue)
    return await reply_to_message(connection, request.message, request.history, request.dialogue)


def referenced_product(question, history):
    for turn in (question, *(normalize_question(turn) for turn in reversed(history))):
        if PRODUCT.search(turn):
            return "MDaemon Messaging Server"
        if ASSORTMENT.search(turn) or NEW_LICENSE.fullmatch(turn) or evidence_question(turn):
            continue
        query = purchase_query(turn)
        if query and len(query) <= 100 and not NEW_LICENSE.fullmatch(query):
            return query
    return None


@app.post("/chat/escalations/status")
async def escalation_status(request: EscalationLookup, response: Response):
    async with catalog_connection() as connection:
        result = await customer_status(connection, request.token)
    if result is None:
        raise HTTPException(status_code=404, detail="Escalation not found")
    response.headers["Cache-Control"] = "no-store"
    return result


@app.get("/manager", dependencies=[Depends(require_manager)], include_in_schema=False)
def manager_page():
    return HTMLResponse(templates.get_template("manager.html").render(title="Обращения менеджеру"))


@app.get("/manager/escalations")
async def get_manager_queue(response: Response, visible_from=Depends(manager_visibility)):
    response.headers["Cache-Control"] = "no-store"
    async with catalog_connection() as connection:
        return {"items": await manager_queue(connection, visible_from)}


@app.get("/manager/demo-orders", include_in_schema=False)
async def demo_orders_page(visible_from=Depends(manager_visibility)):
    async with catalog_connection() as connection:
        orders = await connection.fetch("""
            SELECT number, license_key FROM demo_orders
            WHERE $1::timestamptz IS NULL OR created_at >= $1
            ORDER BY created_at DESC, number DESC LIMIT 20
        """, visible_from)
    return HTMLResponse(
        templates.get_template("demo-orders.html").render(orders=orders),
        headers={"Cache-Control": "no-store"},
    )


class DemoOrderAction(BaseModel):
    number: str | None = Field(default=None, pattern=r"^DEMO-(?:[A-F0-9]{12}|[0-9]{4})$")


@app.post("/manager/demo-orders")
async def update_demo_order(action: DemoOrderAction, response: Response, visible_from=Depends(manager_visibility)):
    response.headers["Cache-Control"] = "no-store"
    async with catalog_connection() as connection:
        if action.number is None:
            return {"number": await create_demo_order(connection), "status": "processing"}
        key = await issue_demo_key(connection, action.number, visible_from)
        if key is None:
            raise HTTPException(status_code=404, detail="Demo order not found")
        return {"number": action.number, "status": "issued", "key": key}


@app.get("/manager/invoices/{invoice_id}")
async def download_saved_invoice(invoice_id: UUID, visible_from=Depends(manager_visibility)):
    async with catalog_connection() as connection:
        pdf = await connection.fetchval("""
            SELECT i.document FROM support_invoices i LEFT JOIN escalations e ON e.id = i.escalation_id
            WHERE i.id = $1 AND ($2::timestamptz IS NULL OR (i.created_at >= $2 AND e.created_at >= $2))
        """, invoice_id, visible_from)
    if pdf is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice_pdf_response(pdf)


@app.get("/manager/invoices", include_in_schema=False)
async def invoice_register(visible_from=Depends(manager_visibility)):
    async with catalog_connection() as connection:
        rows = await connection.fetch("""
            SELECT i.id, i.offer_name, to_char(i.created_at AT TIME ZONE 'Asia/Yekaterinburg', 'DD.MM.YYYY HH24:MI') AS created
            FROM support_invoices i LEFT JOIN escalations e ON e.id = i.escalation_id
            WHERE $1::timestamptz IS NULL OR (i.created_at >= $1 AND e.created_at >= $1)
            ORDER BY i.created_at DESC, i.id DESC LIMIT 100
        """, visible_from)
    return HTMLResponse(
        templates.get_template("invoice-register.html").render(invoices=rows),
        headers={"Cache-Control": "no-store"},
    )


@app.post("/manager/escalations/{escalation_id}/reply")
async def post_manager_reply(escalation_id: int, request: ManagerReply, visible_from=Depends(manager_visibility)):
    reply = request.reply.strip()
    if not reply:
        raise HTTPException(status_code=422, detail="Reply is empty")
    async with catalog_connection() as connection:
        if not await answer_escalation(connection, escalation_id, reply, visible_from):
            raise HTTPException(status_code=409, detail="Escalation is no longer open")
    return {"status": "answered"}
