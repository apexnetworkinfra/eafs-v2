BEGIN;
SET LOCAL lock_timeout='5s';
CREATE SEQUENCE simple_service_report_number;
CREATE TABLE simple_service_reports(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),reference text NOT NULL UNIQUE DEFAULT ('SR-'||nextval('simple_service_report_number')::text),
 employee_id uuid NOT NULL REFERENCES employees,employee_name text NOT NULL,employee_code text,mobile text,email text NOT NULL,
 branch_id uuid NOT NULL REFERENCES branches,branch_name text NOT NULL,
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),service_date date NOT NULL,organization_timezone text NOT NULL,
 issue text NOT NULL CHECK(length(trim(issue)) BETWEEN 1 AND 4000),resolution text NOT NULL CHECK(length(trim(resolution)) BETWEEN 1 AND 8000),next_visit text NOT NULL DEFAULT '' CHECK(length(next_visit)<=2000),
 resolution_status text NOT NULL CHECK(resolution_status IN ('RESOLVED','NOT_RESOLVED')),
 request_key uuid NOT NULL,request_fingerprint text NOT NULL,UNIQUE(employee_id,request_key));
CREATE INDEX simple_reports_branch_date ON simple_service_reports(branch_id,service_date DESC,id);
CREATE INDEX simple_reports_employee_date ON simple_service_reports(employee_id,service_date DESC,id);
CREATE TABLE simple_service_report_events(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),report_id uuid REFERENCES simple_service_reports,actor_id uuid NOT NULL REFERENCES employees,actor_role text NOT NULL,branch_id uuid REFERENCES branches,kind text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),detail jsonb NOT NULL);
CREATE TRIGGER simple_reports_immutable BEFORE UPDATE OR DELETE ON simple_service_reports FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER simple_report_events_immutable BEFORE UPDATE OR DELETE ON simple_service_report_events FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
INSERT INTO schema_migrations(version) VALUES(15);
COMMIT;
