BEGIN;
SET LOCAL lock_timeout='5s';
CREATE TABLE payroll_period_locks(employee_id uuid NOT NULL REFERENCES employees,period date NOT NULL CHECK(extract(day FROM period)=1),paid_at timestamptz,paid_by uuid REFERENCES employees,payment_reference text,PRIMARY KEY(employee_id,period),CHECK((paid_at IS NULL)=(paid_by IS NULL)));
CREATE TABLE attendance_correction_requests(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),employee_id uuid NOT NULL REFERENCES employees,branch_id uuid NOT NULL REFERENCES branches,attendance_date date NOT NULL,issue_type text NOT NULL CHECK(issue_type IN ('MISSING_IN','MISSING_OUT','INCORRECT_STATUS','MISSING_ATTENDANCE','OTHER')),explanation text NOT NULL CHECK(length(trim(explanation)) BETWEEN 1 AND 4000),status text NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','APPROVED','REJECTED')),previous_request_id uuid UNIQUE REFERENCES attendance_correction_requests,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),reviewed_at timestamptz,reviewed_by uuid REFERENCES employees,reviewer_role text,rejection_reason text,revision integer NOT NULL DEFAULT 1,CHECK((status='PENDING')=(reviewed_at IS NULL)));
CREATE UNIQUE INDEX one_pending_correction ON attendance_correction_requests(employee_id,attendance_date,issue_type) WHERE status='PENDING';
CREATE TABLE attendance_adjustments(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,request_id uuid UNIQUE REFERENCES attendance_correction_requests,employee_id uuid NOT NULL REFERENCES employees,branch_id uuid NOT NULL REFERENCES branches,attendance_date date NOT NULL,actor_id uuid NOT NULL REFERENCES employees,actor_role text NOT NULL CHECK(actor_role IN ('MANAGER','LOCATION_ADMIN')),reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 4000),created_at timestamptz NOT NULL DEFAULT clock_timestamp(),prior_state jsonb NOT NULL,new_state jsonb NOT NULL);
CREATE INDEX adjustment_employee_day ON attendance_adjustments(employee_id,attendance_date,seq DESC);
CREATE VIEW effective_attendance_adjustments AS SELECT DISTINCT ON(employee_id,attendance_date) * FROM attendance_adjustments ORDER BY employee_id,attendance_date,seq DESC;
CREATE TABLE correction_audit(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,request_id uuid REFERENCES attendance_correction_requests,employee_id uuid NOT NULL REFERENCES employees,branch_id uuid NOT NULL REFERENCES branches,attendance_date date NOT NULL,actor_id uuid NOT NULL REFERENCES employees,actor_role text NOT NULL,event text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),detail jsonb NOT NULL);
CREATE TABLE correction_events(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,event_key text UNIQUE NOT NULL,recipient_id uuid NOT NULL REFERENCES employees,branch_id uuid NOT NULL REFERENCES branches,request_id uuid REFERENCES attendance_correction_requests,kind text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE correction_commands(actor_id uuid NOT NULL REFERENCES employees,operation_key uuid NOT NULL,request_hash text NOT NULL,response jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),PRIMARY KEY(actor_id,operation_key));
CREATE TRIGGER adjustment_immutable BEFORE UPDATE OR DELETE ON attendance_adjustments FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER correction_audit_immutable BEFORE UPDATE OR DELETE ON correction_audit FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER correction_events_immutable BEFORE UPDATE OR DELETE ON correction_events FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER correction_commands_immutable BEFORE UPDATE OR DELETE ON correction_commands FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE FUNCTION protect_correction_request() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Correction history cannot be deleted'; END IF;
 IF OLD.status<>'PENDING' OR NEW.status='PENDING' OR (to_jsonb(NEW)-ARRAY['status','reviewed_at','reviewed_by','reviewer_role','rejection_reason','revision']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['status','reviewed_at','reviewed_by','reviewer_role','rejection_reason','revision']) THEN RAISE EXCEPTION 'Only a single pending decision is allowed'; END IF;
 IF NEW.reviewed_at IS NULL OR NEW.reviewed_by IS NULL OR NEW.reviewer_role NOT IN ('MANAGER','LOCATION_ADMIN') OR NEW.revision<>OLD.revision+1 THEN RAISE EXCEPTION 'Reviewer and revision required'; END IF;
 RETURN NEW; END $$;
CREATE TRIGGER correction_request_history BEFORE UPDATE OR DELETE ON attendance_correction_requests FOR EACH ROW EXECUTE FUNCTION protect_correction_request();
ALTER TABLE attendance ADD COLUMN administratively_closed boolean NOT NULL DEFAULT false;
-- Replace only the open-session index; no rows or captured evidence are removed.
DROP INDEX one_open_attendance;
CREATE UNIQUE INDEX one_open_attendance ON attendance(employee_id) WHERE punched_out_at IS NULL AND NOT administratively_closed;
CREATE OR REPLACE FUNCTION guard_attendance_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Attendance history cannot be deleted'; END IF;
 IF NOT OLD.administratively_closed AND NEW.administratively_closed AND (to_jsonb(NEW)-'administratively_closed')=(to_jsonb(OLD)-'administratively_closed') THEN
  IF NOT EXISTS(SELECT 1 FROM attendance_adjustments c WHERE c.employee_id=OLD.employee_id AND c.attendance_date=COALESCE(OLD.attendance_date,(OLD.punched_in_at AT TIME ZONE 'Asia/Kolkata')::date) AND c.new_state->>'state' IN ('COMPLETED','FULL_DAY','HALF_DAY','LEAVE')) THEN RAISE EXCEPTION 'Audited adjustment required'; END IF;
  RETURN NEW;
 END IF;
 IF OLD.administratively_closed OR OLD.punched_out_at IS NOT NULL OR (to_jsonb(NEW)-ARRAY['punched_out_at','out_lat','out_lon','out_location']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['punched_out_at','out_lat','out_lon','out_location']) THEN RAISE EXCEPTION 'Attendance history cannot be changed'; END IF;
 IF NEW.punched_out_at IS NULL THEN RAISE EXCEPTION 'Only Punch Out transition is permitted'; END IF;
 RETURN NEW; END $$;
-- Module 8 must read this authority, not sum raw attendance ignoring adjustments.
CREATE VIEW payroll_authoritative_attendance AS
WITH captured AS (
 SELECT employee_id,COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date) AS day,branch_id,
 CASE WHEN bool_or(punched_out_at IS NULL) THEN 'OPEN' ELSE 'COMPLETED' END AS state,
 CASE WHEN bool_or(punched_out_at IS NULL) THEN NULL ELSE sum((extract(epoch FROM punched_out_at-punched_in_at)*1000000)::bigint) END AS working_us
 FROM attendance GROUP BY employee_id,COALESCE(attendance_date,(punched_in_at AT TIME ZONE 'Asia/Kolkata')::date),branch_id
), base AS (
 SELECT employee_id,day,branch_id,state,working_us::bigint,CASE WHEN working_us IS NULL THEN NULL ELSE LEAST(working_us,28800000000)::bigint END AS payable_us FROM captured
 UNION ALL SELECT employee_id,attendance_date,branch_id,status,NULL::bigint,payable_duration_microseconds FROM attendance_manual
)
SELECT COALESCE(a.employee_id,b.employee_id) AS employee_id,COALESCE(a.attendance_date,b.day) AS attendance_date,COALESCE(a.branch_id,b.branch_id) AS branch_id,
 CASE WHEN a.id IS NOT NULL THEN a.new_state->>'state' ELSE b.state END AS state,
 CASE WHEN a.id IS NOT NULL THEN (a.new_state->>'working_duration_microseconds')::bigint ELSE b.working_us END AS working_duration_microseconds,
 CASE WHEN a.id IS NOT NULL THEN (a.new_state->>'payable_duration_microseconds')::bigint ELSE b.payable_us END AS payable_duration_microseconds,
 a.id AS adjustment_id FROM base b FULL JOIN effective_attendance_adjustments a ON a.employee_id=b.employee_id AND a.attendance_date=b.day;
INSERT INTO schema_migrations(version) VALUES(14);
COMMIT;
