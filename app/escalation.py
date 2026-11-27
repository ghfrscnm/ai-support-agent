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
    takeover: bool = False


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
            VALUES ('web', $1) RETURNING id
        """, "manager" if handoff.takeover else "escalated")
        await connection.execute("""
            INSERT INTO messages (conversation_id, role, content)
            SELECT $1, 'user', content FROM unnest($2::text[]) AS content
        """, conversation, [*history, message])
        await connection.execute("""
            INSERT INTO escalations (conversation_id, public_token, summary, wants, reason)
            VALUES ($1, $2, $3, $4, $5)
        """, conversation, token, handoff.summary, message, handoff.reason)


async def manager_queue(connection, visible_from=None):
    rows = await connection.fetch("""
        SELECT id, summary, wants, reason, created_at,
               ARRAY(SELECT i.id FROM support_invoices i WHERE i.escalation_id = escalations.id
                     ORDER BY i.created_at, i.id) AS invoices,
               ARRAY(SELECT CASE WHEN m.role = 'manager' THEN 'Менеджер: ' || m.content ELSE m.content END
                     FROM messages m JOIN conversations c ON c.id = m.conversation_id
                     WHERE m.conversation_id = escalations.conversation_id
                       AND (m.role = 'user' OR (m.role = 'manager' AND c.status = 'manager'))
                     ORDER BY m.id) AS context
        FROM escalations
        WHERE status = 'open' AND ($1::timestamptz IS NULL OR created_at >= $1)
        ORDER BY created_at, id
        LIMIT 50
    """, visible_from)
    return [dict(row) for row in rows]


async def answer_escalation(connection, escalation_id, answer, visible_from=None):
    async with connection.transaction():
        conversation = await connection.fetchval("""
            UPDATE escalations SET manager_reply = $2, status = 'answered', answered_at = now()
            WHERE id = $1 AND status = 'open' AND ($3::timestamptz IS NULL OR created_at >= $3)
            RETURNING conversation_id
        """, escalation_id, answer, visible_from)
        if conversation is None:
            return False
        await connection.execute("""
            INSERT INTO messages (conversation_id, role, content)
            VALUES ($1, 'manager', $2)
        """, conversation, answer)
        await connection.execute(
            "UPDATE conversations SET status = 'active' WHERE id = $1 AND status <> 'manager'", conversation
        )
    return True


async def customer_status(connection, token):
    row = await connection.fetchrow("""
        SELECT e.status, e.manager_reply AS reply, e.summary, e.conversation_id, c.status AS conversation_status
        FROM escalations e JOIN conversations c ON c.id = e.conversation_id
        WHERE e.public_token = $1
    """, token)
    if row is None:
        return None
    result = {key: row[key] for key in ("status", "reply", "summary")}
    if row["conversation_status"] == "manager":
        messages = await connection.fetch("""
            SELECT id, content FROM messages WHERE conversation_id = $1 AND role = 'manager' ORDER BY id
        """, row["conversation_id"])
        result["messages"] = [dict(message) for message in messages]
    return result


async def append_to_manager_chat(connection, token, request_id, message):
    async with connection.transaction():
        ticket = await connection.fetchrow("""
            SELECT e.id, e.conversation_id
            FROM escalations e JOIN conversations c ON c.id = e.conversation_id
            WHERE e.public_token = $1 AND c.status = 'manager'
            FOR UPDATE OF e
        """, token)
        if ticket is None:
            return False
        if request_id and await connection.fetchval("""
            SELECT id FROM messages WHERE conversation_id = $1 AND meta->>'request_id' = $2
        """, ticket["conversation_id"], str(request_id)):
            return True
        await connection.execute("""
            INSERT INTO messages (conversation_id, role, content, meta)
            VALUES ($1, 'user', $2, jsonb_build_object('request_id', $3::text))
        """, ticket["conversation_id"], message, str(request_id) if request_id else None)
        await connection.execute("""
            UPDATE escalations SET status = 'open', wants = $2, answered_at = NULL WHERE id = $1
        """, ticket["id"], message)
        return True
