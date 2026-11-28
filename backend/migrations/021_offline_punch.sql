BEGIN;
SET LOCAL lock_timeout='5s';
-- Offline punch: the phone saved the punch without internet and sent it later.
-- The punch time is the time on the phone at capture; this table keeps when it reached the server.
CREATE TABLE attendance_offline(
  attendance_id uuid NOT NULL REFERENCES attendance(id),
  kind text NOT NULL CHECK(kind IN ('IN','OUT')),
  captured_at timestamptz NOT NULL,
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK(received_at >= captured_at - interval '2 minutes'),
  PRIMARY KEY(attendance_id,kind));
CREATE TRIGGER immutable_attendance_offline BEFORE UPDATE OR DELETE ON attendance_offline FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
INSERT INTO schema_migrations(version) VALUES(21);
COMMIT;
