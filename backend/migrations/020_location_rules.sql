BEGIN;
SET LOCAL lock_timeout='5s';
-- Location rules per employee (Office / Field / Off) and place names for punches.
ALTER TABLE employees ADD COLUMN location_rule text NOT NULL DEFAULT 'OFFICE'
  CHECK(location_rule IN ('OFFICE','FIELD','OFF'));

-- "Off" employees may punch without GPS: the punch is marked location_exempt.
ALTER TABLE attendance ADD COLUMN location_exempt boolean NOT NULL DEFAULT false;
ALTER TABLE attendance ALTER COLUMN in_lat DROP NOT NULL, ALTER COLUMN in_lon DROP NOT NULL;
ALTER TABLE attendance DROP CONSTRAINT attendance_check;
ALTER TABLE attendance ADD CONSTRAINT attendance_punch_out_shape CHECK(punched_out_at IS NULL OR
 (punched_out_at >= punched_in_at AND (location_exempt OR (out_lat IS NOT NULL AND out_lon IS NOT NULL))));
ALTER TABLE attendance DROP CONSTRAINT new_capture_metadata;
ALTER TABLE attendance ADD CONSTRAINT new_capture_metadata CHECK(capture_version=0 OR
 (selfie_upload_id IS NOT NULL AND (
   (location_exempt AND in_location IS NULL AND in_lat IS NULL AND in_lon IS NULL
     AND (punched_out_at IS NULL OR (out_location IS NULL AND out_lat IS NULL AND out_lon IS NULL)))
   OR (NOT location_exempt AND valid_attendance_location(in_location) IS TRUE
     AND in_lat=(in_location->>'latitude')::numeric AND in_lon=(in_location->>'longitude')::numeric
     AND (punched_out_at IS NULL OR (valid_attendance_location(out_location) IS TRUE
     AND out_lat=(out_location->>'latitude')::numeric AND out_lon=(out_location->>'longitude')::numeric))))));

DO $$
DECLARE c text;
BEGIN
  SELECT conname INTO c FROM pg_constraint
   WHERE conrelid='attendance_events'::regclass AND contype='c' AND pg_get_constraintdef(oid) LIKE '%DUTY_REPORT_SUBMITTED%report_id%';
  IF c IS NULL THEN RAISE EXCEPTION 'attendance_events kind/location check not found'; END IF;
  EXECUTE format('ALTER TABLE attendance_events DROP CONSTRAINT %I', c);
END $$;
ALTER TABLE attendance_events ADD CONSTRAINT attendance_event_shape CHECK(
  (kind='DUTY_REPORT_SUBMITTED' AND report_id IS NOT NULL AND location IS NULL)
  OR (kind IN ('PUNCH_IN','PUNCH_OUT') AND report_id IS NULL));

-- Place names from the phone ("Palayamkottai, Tirunelveli"); coordinates stay the evidence.
CREATE TABLE attendance_places(
  attendance_id uuid NOT NULL REFERENCES attendance(id),
  kind text NOT NULL CHECK(kind IN ('IN','OUT')),
  place text NOT NULL CHECK(length(trim(place)) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY(attendance_id,kind));
CREATE TRIGGER immutable_attendance_places BEFORE UPDATE OR DELETE ON attendance_places FOR EACH ROW EXECUTE FUNCTION prevent_history_change();

INSERT INTO schema_migrations(version) VALUES(20);
COMMIT;
