BEGIN;
SET LOCAL lock_timeout = '5s';
CREATE OR REPLACE FUNCTION valid_attendance_location(v jsonb) RETURNS boolean LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
 IF v IS NULL OR jsonb_typeof(v) <> 'object' THEN RETURN false; END IF;
 RETURN (SELECT count(*)=5 FROM jsonb_object_keys(v))
 AND jsonb_typeof(v->'latitude')='number' AND (v->>'latitude')::numeric BETWEEN -90 AND 90
 AND jsonb_typeof(v->'longitude')='number' AND (v->>'longitude')::numeric BETWEEN -180 AND 180
 AND jsonb_typeof(v->'accuracy_m')='number' AND (v->>'accuracy_m')::numeric BETWEEN 0 AND 20000000
 AND jsonb_typeof(v->'age_ms')='number' AND (v->>'age_ms') ~ '^[0-9]+$' AND (v->>'age_ms')::numeric BETWEEN 0 AND 30000
 AND v->>'precision' IN ('PRECISE','APPROXIMATE');
EXCEPTION WHEN OTHERS THEN RETURN false;
END $$;
CREATE FUNCTION valid_nonnegative_counts(v jsonb) RETURNS boolean LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE k text; n jsonb;
BEGIN
 IF v IS NULL OR jsonb_typeof(v)<>'object' THEN RETURN false; END IF;
 FOR k,n IN SELECT * FROM jsonb_each(v) LOOP
  IF length(trim(k)) NOT BETWEEN 1 AND 80 OR jsonb_typeof(n)<>'number' OR n::text !~ '^[0-9]+$'
   OR n::text::numeric>2147483647 THEN RETURN false; END IF;
 END LOOP;
 RETURN true;
EXCEPTION WHEN OTHERS THEN RETURN false;
END $$;
ALTER TABLE attendance ADD CONSTRAINT new_capture_metadata CHECK(capture_version=0 OR
 (selfie_upload_id IS NOT NULL AND valid_attendance_location(in_location) IS TRUE
 AND in_lat=(in_location->>'latitude')::numeric AND in_lon=(in_location->>'longitude')::numeric
 AND (punched_out_at IS NULL OR (valid_attendance_location(out_location) IS TRUE
 AND out_lat=(out_location->>'latitude')::numeric AND out_lon=(out_location->>'longitude')::numeric))));
ALTER TABLE duty_reports ADD CONSTRAINT report_pdf_counts CHECK(form_schema_version='legacy-v0' OR
 (form_schema_version='pdf-v1-provisional' AND valid_nonnegative_counts(activity_counts)
 AND activity_counts ?& ARRAY['scanning','record_shifting','refilling','merging','supporting_work','quality_check','bookmark']
 AND activity_counts - ARRAY['scanning','record_shifting','refilling','merging','supporting_work','quality_check','bookmark'] = '{}'::jsonb AND valid_nonnegative_counts(other_counts)));
CREATE TRIGGER immutable_attendance_events BEFORE UPDATE OR DELETE ON attendance_events FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER immutable_attendance_commands BEFORE UPDATE OR DELETE ON attendance_commands FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER immutable_duty_reports BEFORE UPDATE OR DELETE ON duty_reports FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER immutable_selfie_metadata BEFORE UPDATE OR DELETE ON attendance_selfie_uploads FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE FUNCTION guard_attendance_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Attendance history cannot be deleted'; END IF;
 IF OLD.punched_out_at IS NOT NULL OR
 (to_jsonb(NEW)-ARRAY['punched_out_at','out_lat','out_lon','out_location']) IS DISTINCT FROM
 (to_jsonb(OLD)-ARRAY['punched_out_at','out_lat','out_lon','out_location'])
 THEN RAISE EXCEPTION 'Attendance history cannot be changed'; END IF;
 IF NEW.punched_out_at IS NULL THEN RAISE EXCEPTION 'Only Punch Out transition is permitted'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER protect_attendance_history BEFORE UPDATE OR DELETE ON attendance FOR EACH ROW EXECUTE FUNCTION guard_attendance_snapshot();
CREATE FUNCTION check_attendance_capture() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE a attendance; e attendance_events; r duty_reports;
BEGIN
 SELECT * INTO a FROM attendance WHERE id=NEW.id;
 IF a.capture_version=0 THEN RETURN NULL; END IF;
 IF NOT EXISTS(SELECT 1 FROM attendance_selfie_uploads u WHERE u.id=a.selfie_upload_id AND u.employee_id=a.employee_id AND u.storage_key=a.selfie_storage_key)
 THEN RAISE EXCEPTION 'Selfie ownership mismatch'; END IF;
 SELECT * INTO e FROM attendance_events WHERE attendance_id=a.id AND kind='PUNCH_IN';
 IF e.id IS NULL OR e.actor_id<>a.employee_id OR e.occurred_at<>a.punched_in_at OR e.location IS DISTINCT FROM a.in_location
 THEN RAISE EXCEPTION 'Punch In event required'; END IF;
 IF a.punched_out_at IS NOT NULL THEN
  SELECT * INTO e FROM attendance_events WHERE attendance_id=a.id AND kind='PUNCH_OUT';
  IF e.id IS NULL OR e.actor_id<>a.employee_id OR e.occurred_at<>a.punched_out_at OR e.location IS DISTINCT FROM a.out_location
  THEN RAISE EXCEPTION 'Punch Out event required'; END IF;
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER attendance_capture_consistency AFTER INSERT OR UPDATE ON attendance
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_attendance_capture();
CREATE FUNCTION check_duty_report_event() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.form_schema_version='legacy-v0' THEN
  IF EXISTS(SELECT 1 FROM attendance WHERE id=NEW.attendance_id AND capture_version=1)
  THEN RAISE EXCEPTION 'New captures require a validated report'; END IF;
  RETURN NULL;
 END IF;
 IF NOT EXISTS(SELECT 1 FROM attendance_events e JOIN attendance a ON a.id=e.attendance_id
  WHERE e.report_id=NEW.id AND e.attendance_id=NEW.attendance_id AND e.kind='DUTY_REPORT_SUBMITTED'
  AND e.actor_id=a.employee_id AND e.occurred_at=NEW.submitted_at)
 THEN RAISE EXCEPTION 'Duty report event required'; END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER duty_report_event_consistency AFTER INSERT ON duty_reports
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION check_duty_report_event();
INSERT INTO schema_migrations(version) VALUES(4);
COMMIT;
