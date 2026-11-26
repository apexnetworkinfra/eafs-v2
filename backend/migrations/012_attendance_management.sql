BEGIN;
ALTER TABLE branches ADD COLUMN attendance_timezone text;
CREATE TABLE attendance_shift_assignments(
 employee_id uuid NOT NULL REFERENCES employees,attendance_date date NOT NULL,branch_id uuid REFERENCES branches,
 label text NOT NULL DEFAULT '',starts_at timestamptz NOT NULL,ends_at timestamptz,
 CHECK(ends_at IS NULL OR ends_at>starts_at),PRIMARY KEY(employee_id,attendance_date));
CREATE TABLE attendance_day_rules(branch_id uuid NOT NULL REFERENCES branches,attendance_date date NOT NULL,
 kind text NOT NULL CHECK(kind IN ('WEEKLY_OFF','HOLIDAY')),label text NOT NULL DEFAULT '',PRIMARY KEY(branch_id,attendance_date));
ALTER TABLE attendance ADD COLUMN attendance_date date;
ALTER TABLE attendance ADD COLUMN attendance_timezone text;
ALTER TABLE attendance ADD COLUMN shift_start_at timestamptz;
ALTER TABLE attendance ADD COLUMN shift_end_at timestamptz;
ALTER TABLE attendance ADD COLUMN shift_label text;
ALTER TABLE attendance ADD COLUMN policy_version integer NOT NULL DEFAULT 0;
ALTER TABLE attendance ALTER COLUMN policy_version SET DEFAULT 4;
ALTER TABLE attendance ADD COLUMN working_duration_microseconds bigint GENERATED ALWAYS AS ((extract(epoch FROM punched_out_at-punched_in_at)*1000000)::bigint) STORED;
ALTER TABLE attendance ADD COLUMN payable_duration_microseconds bigint GENERATED ALWAYS AS (CASE WHEN punched_out_at IS NULL THEN NULL ELSE LEAST((extract(epoch FROM punched_out_at-punched_in_at)*1000000)::bigint,28800000000) END) STORED;
-- PostgreSQL LEAST ignores NULL; explicitly expose NULL for an open session through APIs.
CREATE UNIQUE INDEX one_module4_attendance_day ON attendance(employee_id,attendance_date) WHERE policy_version=4;
CREATE TABLE attendance_manual(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),employee_id uuid NOT NULL REFERENCES employees,branch_id uuid NOT NULL REFERENCES branches,
 attendance_date date NOT NULL,timezone text NOT NULL,status text NOT NULL CHECK(status IN ('FULL_DAY','HALF_DAY','LEAVE')),
 reason text NOT NULL DEFAULT '',created_by uuid NOT NULL REFERENCES employees,updated_by uuid NOT NULL REFERENCES employees,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 payable_duration_microseconds bigint GENERATED ALWAYS AS (CASE status WHEN 'FULL_DAY' THEN 28800000000 WHEN 'HALF_DAY' THEN 14400000000 ELSE 0 END) STORED,
 UNIQUE(employee_id,attendance_date));
CREATE TABLE attendance_manual_history(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),manual_id uuid NOT NULL REFERENCES attendance_manual,
 actor_id uuid NOT NULL REFERENCES employees,changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),previous_value jsonb,current_value jsonb NOT NULL);
CREATE FUNCTION attendance_day_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 PERFORM 1 FROM employees WHERE id=NEW.employee_id FOR UPDATE;
 IF TG_TABLE_NAME='attendance' THEN
  IF NEW.capture_version=0 THEN NEW.policy_version=0; END IF;
  IF NEW.policy_version=4 THEN
   NEW.attendance_date=COALESCE(NEW.attendance_date,(NEW.punched_in_at AT TIME ZONE COALESCE(NEW.attendance_timezone,'Asia/Kolkata'))::date);
   IF EXISTS(SELECT 1 FROM attendance_manual m WHERE m.employee_id=NEW.employee_id AND m.attendance_date=NEW.attendance_date)
   OR EXISTS(SELECT 1 FROM attendance a WHERE a.employee_id=NEW.employee_id AND COALESCE(a.attendance_date,(a.punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)=NEW.attendance_date) THEN RAISE EXCEPTION 'Attendance day already recorded' USING ERRCODE='23505'; END IF;
  END IF;
 ELSE
  IF TG_OP='UPDATE' AND (NEW.employee_id<>OLD.employee_id OR NEW.attendance_date<>OLD.attendance_date OR NEW.branch_id<>OLD.branch_id) THEN RAISE EXCEPTION 'Manual attendance identity cannot change'; END IF;
  IF EXISTS(SELECT 1 FROM attendance a WHERE a.employee_id=NEW.employee_id AND (COALESCE(a.attendance_date,(a.punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)=NEW.attendance_date OR (a.punched_out_at IS NULL AND COALESCE(a.attendance_date,(a.punched_in_at AT TIME ZONE 'Asia/Kolkata')::date)<=NEW.attendance_date))) THEN RAISE EXCEPTION 'Real attendance conflicts with manual entry' USING ERRCODE='23505'; END IF;
 END IF;
 RETURN NEW; END $$;
CREATE TRIGGER attendance_unique_day BEFORE INSERT ON attendance FOR EACH ROW EXECUTE FUNCTION attendance_day_guard();
CREATE TRIGGER manual_attendance_guard BEFORE INSERT OR UPDATE ON attendance_manual FOR EACH ROW EXECUTE FUNCTION attendance_day_guard();
CREATE FUNCTION record_manual_history() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 INSERT INTO attendance_manual_history(manual_id,actor_id,previous_value,current_value) VALUES(NEW.id,NEW.updated_by,CASE WHEN TG_OP='UPDATE' THEN to_jsonb(OLD) ELSE NULL END,to_jsonb(NEW));RETURN NEW; END $$;
CREATE TRIGGER manual_attendance_audit AFTER INSERT OR UPDATE ON attendance_manual FOR EACH ROW EXECUTE FUNCTION record_manual_history();
CREATE FUNCTION immutable_manual_audit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Attendance audit history is immutable';END $$;
CREATE TRIGGER manual_history_immutable BEFORE UPDATE OR DELETE ON attendance_manual_history FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
INSERT INTO schema_migrations(version) VALUES(12);
COMMIT;
