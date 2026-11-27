CREATE TABLE IF NOT EXISTS support_invoices (
    id uuid PRIMARY KEY,
    escalation_id bigint NOT NULL REFERENCES escalations(id) ON DELETE CASCADE,
    request_fingerprint text NOT NULL,
    offer_name text NOT NULL,
    document bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS support_invoices_escalation_idx
    ON support_invoices (escalation_id, created_at);
