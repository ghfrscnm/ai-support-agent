"""Persist requests that need a manager and route replies to the customer."""

from dataclasses import dataclass
from decimal import Decimal
import re


DISCOUNT = re.compile(r"\b(?:скидк\w*|дисконт\w*)\b", re.IGNORECASE)
PERCENT = re.compile(r"(?<![\d,.\-])(\d{1,6}(?:[,.]\d{1,6})?)\s*(?:%|процент\w*)", re.IGNORECASE)
MANAGER = r"(?:менеджер|оператор|сотрудник)\w*"
HUMAN_REQUEST = re.compile(
    rf"\b(?:позов\w*|подключ\w*|приглас\w*|соедин\w*|переключ\w*|переда\w*|хочу\s+(?:поговорить|связаться))\b"
    rf"[^.!?]{{0,45}}\b{MANAGER}\b|\b(?:нужен|нужна)\s+{MANAGER}\b",
    re.IGNORECASE,
)


def requests_manager(message):
    return bool(HUMAN_REQUEST.search(message))


def mentions_discount(message):
    return bool(DISCOUNT.search(message))


@dataclass(frozen=True)
class Handoff:
    summary: str
    reason: str
    reply: str


def requested_discount(message):
    discount = DISCOUNT.search(message)
    if discount is None:
        return None
    percentages = list(PERCENT.finditer(message))
    if not percentages:
        return None
    closest = min(percentages, key=lambda match: abs(match.start() - discount.start()))
    value = Decimal(closest[1].replace(",", "."))
    return value if Decimal(0) < value <= Decimal(100) else None


async def create_escalation(connection, token, message, history, handoff: Handoff):
    async with connection.transaction():
        await connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1::text, 0))", str(token)
        )
        if await connection.fetchval("SELECT id FROM escalations WHERE public_token = $1", token):
            return
        conversation = await connection.fetchval("""
            INSERT INTO conversations (channel, status)
            VALUES ('web', 'escalated') RETURNING id
        """)
        await connection.execute("""
            INSERT INTO messages (conversation_id, role, content)
            SELECT $1, 'user', content FROM unnest($2::text[]) AS content
        """, conversation, [*history, message])
        await connection.execute("""
            INSERT INTO escalations (conversation_id, public_token, summary, wants, reason)
            VALUES ($1, $2, $3, $4, $5)
        """, conversation, token, handoff.summary, message, handoff.reason)


async def manager_queue(connection):
    rows = await connection.fetch("""
        SELECT id, summary, wants, reason, created_at,
               ARRAY(SELECT content FROM messages
                     WHERE conversation_id = escalations.conversation_id AND role = 'user'
                     ORDER BY id) AS context
        FROM escalations
        WHERE status = 'open'
        ORDER BY created_at, id
        LIMIT 50
    """)
    return [dict(row) for row in rows]


async def answer_escalation(connection, escalation_id, answer):
    async with connection.transaction():
        conversation = await connection.fetchval("""
            UPDATE escalations SET manager_reply = $2, status = 'answered', answered_at = now()
            WHERE id = $1 AND status = 'open'
            RETURNING conversation_id
        """, escalation_id, answer)
        if conversation is None:
            return False
        await connection.execute("""
            INSERT INTO messages (conversation_id, role, content)
            VALUES ($1, 'manager', $2)
        """, conversation, answer)
        await connection.execute(
            "UPDATE conversations SET status = 'active' WHERE id = $1", conversation
        )
    return True


async def customer_status(connection, token):
    row = await connection.fetchrow("""
        SELECT status, manager_reply AS reply, summary FROM escalations WHERE public_token = $1
    """, token)
    return dict(row) if row else None
