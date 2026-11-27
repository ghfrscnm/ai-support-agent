"""Keep issued demo invoices and attach them to a manager request."""

from hashlib import sha256
import json
from uuid import uuid4

from .escalation import Handoff, create_escalation


class InvoiceRequestConflict(ValueError):
    pass


class ManagerConversationMissing(ValueError):
    pass


def invoice_fingerprint(offer_id, company, inn, manager_token):
    payload = json.dumps([offer_id, company, inn, str(manager_token) if manager_token else None])
    return sha256(payload.encode()).hexdigest()


async def existing_invoice(connection, invoice_id, fingerprint):
    row = await connection.fetchrow(
        "SELECT request_fingerprint, document FROM support_invoices WHERE id = $1", invoice_id
    )
    if row is None:
        return None
    if row["request_fingerprint"] != fingerprint:
        raise InvoiceRequestConflict
    return row["document"]


async def save_invoice(connection, invoice_id, fingerprint, pdf, card, manager_token):
    summary = f"Клиент запросил счёт на позицию «{card['name']}»."
    async with connection.transaction():
        await connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended($1::text, 1))", str(invoice_id)
        )
        if existing := await existing_invoice(connection, invoice_id, fingerprint):
            return existing

        if manager_token is None:
            escalation_token = uuid4()
            await create_escalation(
                connection, escalation_token, summary, [],
                Handoff(summary, "Демонстрационный счёт сформирован и сохранён.", ""),
            )
            ticket_id = await connection.fetchval(
                "SELECT id FROM escalations WHERE public_token = $1", escalation_token
            )
        else:
            row = await connection.fetchrow("""
                SELECT e.id, e.conversation_id
                FROM escalations e JOIN conversations c ON c.id = e.conversation_id
                WHERE e.public_token = $1 AND c.status = 'manager'
                FOR UPDATE OF e
            """, manager_token)
            if row is None:
                raise ManagerConversationMissing
            ticket_id = row["id"]
            await connection.execute("""
                INSERT INTO messages (conversation_id, role, content)
                VALUES ($1, 'user', $2)
            """, row["conversation_id"], summary)
            await connection.execute("""
                UPDATE escalations SET status = 'open', wants = $2, answered_at = NULL WHERE id = $1
            """, ticket_id, summary)

        await connection.execute("""
            INSERT INTO support_invoices (id, escalation_id, request_fingerprint, offer_name, document)
            VALUES ($1, $2, $3, $4, $5)
        """, invoice_id, ticket_id, fingerprint, card["name"], pdf)
    return pdf
