BEGIN;
SET LOCAL lock_timeout = '5s';
-- Only the obsolete reporting prerequisite is removed. No rows or history are
-- changed; selfie/location/event consistency and immutability triggers remain.
DROP TRIGGER attendance_duty_gate ON attendance;
INSERT INTO schema_migrations(version) VALUES(9);
COMMIT;
