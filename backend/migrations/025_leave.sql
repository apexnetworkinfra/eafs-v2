BEGIN;
SET LOCAL lock_timeout='5s';
-- Step 6: leave requests with approvals. Additive only; attendance evidence is never rewritten.
-- branch_id is NULL only for a Manager without a branch. LOP = Loss of Pay (no balance, unpaid).
CREATE TABLE leave_requests(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),employee_id uuid NOT NULL REFERENCES employees,branch_id uuid REFERENCES branches,
 kind text NOT NULL CHECK(kind IN ('CL','SL','EL','LOP')),start_date date NOT NULL,end_date date NOT NULL,
 half text NOT NULL DEFAULT 'NONE' CHECK(half IN ('NONE','FIRST','SECOND')),days numeric(4,1) NOT NULL CHECK(days>0),
 reason text NOT NULL DEFAULT '' CHECK(length(reason)<=1000),status text NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
 request_key uuid NOT NULL,fingerprint text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(end_date>=start_date),CHECK(half='NONE' OR start_date=end_date),UNIQUE(employee_id,request_key));
CREATE INDEX leave_requests_employee_dates ON leave_requests(employee_id,start_date,end_date);
CREATE INDEX leave_requests_status_branch ON leave_requests(status,branch_id,created_at DESC);
CREATE INDEX leave_requests_approved_days ON leave_requests(start_date,end_date) WHERE status='APPROVED';
-- Only the status may change, and only forwards: PENDING -> APPROVED/REJECTED/CANCELLED, APPROVED -> CANCELLED.
CREATE FUNCTION protect_leave_request() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Leave history cannot be deleted'; END IF;
 IF (to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') THEN RAISE EXCEPTION 'Only the leave status may change'; END IF;
 IF NOT ((OLD.status='PENDING' AND NEW.status IN ('APPROVED','REJECTED','CANCELLED')) OR (OLD.status='APPROVED' AND NEW.status='CANCELLED')) THEN RAISE EXCEPTION 'Invalid leave status change'; END IF;
 RETURN NEW; END $$;
CREATE TRIGGER leave_request_history BEFORE UPDATE OR DELETE ON leave_requests FOR EACH ROW EXECUTE FUNCTION protect_leave_request();
CREATE TABLE leave_request_events(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,request_id uuid NOT NULL REFERENCES leave_requests,
 kind text NOT NULL CHECK(kind IN ('SUBMITTED','APPROVED','REJECTED','CANCELLED')),actor_id uuid NOT NULL REFERENCES employees,actor_role text NOT NULL,
 note text NOT NULL DEFAULT '' CHECK(length(note)<=1000),created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX leave_request_events_request ON leave_request_events(request_id,seq);
CREATE TRIGGER leave_request_events_immutable BEFORE UPDATE OR DELETE ON leave_request_events FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TABLE leave_adjustments(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,employee_id uuid NOT NULL REFERENCES employees,
 year integer NOT NULL CHECK(year BETWEEN 2000 AND 2100),kind text NOT NULL CHECK(kind IN ('CL','SL','EL')),days numeric(4,1) NOT NULL CHECK(days<>0),
 reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 1000),created_by uuid NOT NULL REFERENCES employees,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX leave_adjustments_employee_year ON leave_adjustments(employee_id,year);
CREATE TRIGGER leave_adjustments_immutable BEFORE UPDATE OR DELETE ON leave_adjustments FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
ALTER TABLE notifications DROP CONSTRAINT notifications_target_check;
ALTER TABLE notifications ADD CONSTRAINT notifications_target_check CHECK(target IN ('Attendance','Corrections','Shifts','Tasks','LegacyTasks','Payroll','Announcements','Celebrations','Leave'));
INSERT INTO schema_migrations(version) VALUES(25);
COMMIT;
