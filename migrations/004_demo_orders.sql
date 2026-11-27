CREATE TABLE IF NOT EXISTS demo_orders (
    number TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    issued_at TIMESTAMPTZ,
    license_key TEXT UNIQUE,
    CHECK ((issued_at IS NULL) = (license_key IS NULL))
);

INSERT INTO demo_orders (number, issued_at, license_key)
VALUES ('DEMO-1001', now(), 'TEST-EXAMPLE-1001'), ('DEMO-1002', NULL, NULL)
ON CONFLICT (number) DO NOTHING;
