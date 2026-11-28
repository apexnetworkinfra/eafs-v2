BEGIN;
SET LOCAL lock_timeout='5s';
-- Phones that receive push notifications (Firebase Cloud Messaging). One token per app install.
CREATE TABLE push_devices(
 token text PRIMARY KEY CHECK(length(token) BETWEEN 20 AND 4096),
 employee_id uuid NOT NULL REFERENCES employees,
 app text NOT NULL CHECK(app IN ('EMPLOYEE','ADMIN')),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX push_devices_employee ON push_devices(employee_id);
-- Each notification is pushed at most once.
CREATE TABLE notification_push(
 notification_id uuid PRIMARY KEY REFERENCES notifications,
 claimed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 delivered integer NOT NULL DEFAULT 0);
-- Encrypted server settings uploaded by the Manager (Firebase service account key).
CREATE TABLE secure_settings(
 name text PRIMARY KEY CHECK(name IN ('FIREBASE_SERVICE_ACCOUNT')),
 value bytea NOT NULL,
 summary jsonb NOT NULL DEFAULT '{}',
 updated_by uuid NOT NULL REFERENCES employees,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp());
INSERT INTO schema_migrations(version) VALUES(23);
COMMIT;
