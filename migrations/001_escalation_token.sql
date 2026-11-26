ALTER TABLE escalations ADD COLUMN IF NOT EXISTS public_token uuid;
CREATE UNIQUE INDEX IF NOT EXISTS escalations_public_token_idx
    ON escalations (public_token);
