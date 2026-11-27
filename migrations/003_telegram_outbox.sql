CREATE TABLE IF NOT EXISTS support_notification_outbox (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    escalation_id bigint NOT NULL REFERENCES escalations(id) ON DELETE CASCADE,
    attempts integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    sent_at timestamptz,
    failed_at timestamptz
);

CREATE INDEX IF NOT EXISTS support_notification_pending_idx
    ON support_notification_outbox (next_attempt_at, id)
    WHERE sent_at IS NULL AND failed_at IS NULL;

CREATE OR REPLACE FUNCTION queue_support_notification() RETURNS trigger AS $$
BEGIN
    IF NEW.status = 'open' AND (TG_OP = 'INSERT' OR OLD.status IS DISTINCT FROM 'open') THEN
        INSERT INTO support_notification_outbox (escalation_id) VALUES (NEW.id);
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS support_notification_on_open ON escalations;
CREATE TRIGGER support_notification_on_open
AFTER INSERT OR UPDATE OF status ON escalations
FOR EACH ROW EXECUTE FUNCTION queue_support_notification();
