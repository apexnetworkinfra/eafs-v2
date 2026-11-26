BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE TABLE attendance_selfie_uploads (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), employee_id uuid NOT NULL REFERENCES employees(id),
 storage_key text NOT NULL UNIQUE, byte_size bigint NOT NULL CHECK(byte_size BETWEEN 1 AND 10485760),
 sha256 text NOT NULL CHECK(length(sha256)=64), created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL DEFAULT clock_timestamp()+interval '15 minutes'
);
ALTER TABLE attendance ADD COLUMN selfie_upload_id uuid UNIQUE REFERENCES attendance_selfie_uploads(id);
ALTER TABLE attendance ADD COLUMN in_location jsonb;
ALTER TABLE attendance ADD COLUMN out_location jsonb;
ALTER TABLE attendance ADD COLUMN capture_version integer NOT NULL DEFAULT 0 CHECK(capture_version IN (0,1));
ALTER TABLE attendance ALTER COLUMN capture_version SET DEFAULT 1;
ALTER TABLE duty_reports ADD COLUMN form_schema_version text NOT NULL DEFAULT 'legacy-v0';
ALTER TABLE duty_reports ALTER COLUMN form_schema_version SET DEFAULT 'pdf-v1-provisional';
ALTER TABLE duty_reports ADD COLUMN other_counts jsonb NOT NULL DEFAULT '{}';
CREATE TABLE attendance_commands (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), actor_id uuid NOT NULL REFERENCES employees(id),
 operation text NOT NULL CHECK(operation IN ('SELFIE_UPLOAD','PUNCH_IN','DUTY_REPORT','PUNCH_OUT')),
 operation_key uuid NOT NULL, request_hash text NOT NULL, status integer NOT NULL,
 response jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(actor_id,operation,operation_key)
);
CREATE TABLE attendance_events (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), attendance_id uuid NOT NULL REFERENCES attendance(id),
 actor_id uuid NOT NULL REFERENCES employees(id),
 kind text NOT NULL CHECK(kind IN ('PUNCH_IN','DUTY_REPORT_SUBMITTED','PUNCH_OUT')),
 occurred_at timestamptz NOT NULL, location jsonb, report_id uuid REFERENCES duty_reports(id),
 command_id uuid NOT NULL UNIQUE REFERENCES attendance_commands(id) DEFERRABLE INITIALLY DEFERRED,
 UNIQUE(attendance_id,kind),
 CHECK((kind='DUTY_REPORT_SUBMITTED' AND report_id IS NOT NULL AND location IS NULL)
 OR (kind IN ('PUNCH_IN','PUNCH_OUT') AND location IS NOT NULL AND report_id IS NULL))
);
CREATE INDEX attendance_employee_time ON attendance(employee_id,punched_in_at DESC,id DESC);
CREATE INDEX attendance_events_history ON attendance_events(attendance_id,occurred_at,id);
CREATE INDEX attendance_pending_uploads ON attendance_selfie_uploads(expires_at);
INSERT INTO schema_migrations(version) VALUES(3);
COMMIT;
