BEGIN;
CREATE TABLE auth_sessions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), employee_id uuid NOT NULL REFERENCES employees(id),
 token_hash text NOT NULL UNIQUE CHECK(length(token_hash)=64),
 created_at timestamptz NOT NULL DEFAULT now(), expires_at timestamptz NOT NULL,
 revoked_at timestamptz, CHECK(expires_at>created_at)
);
CREATE INDEX auth_sessions_employee ON auth_sessions(employee_id);
CREATE TABLE login_attempts (
 key_hash text PRIMARY KEY, window_start timestamptz NOT NULL DEFAULT now(), failures integer NOT NULL DEFAULT 0
);
INSERT INTO schema_migrations(version) VALUES (2);
COMMIT;
