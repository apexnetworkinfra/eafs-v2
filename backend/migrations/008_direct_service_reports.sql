BEGIN;
SET LOCAL lock_timeout='5s';
CREATE TABLE direct_service_reports (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 employee_id uuid NOT NULL REFERENCES employees(id), employee_name text NOT NULL,
 service_date date NOT NULL, customer_site text NOT NULL CHECK(length(trim(customer_site)) BETWEEN 1 AND 200),
 service_address text NOT NULL CHECK(length(trim(service_address)) BETWEEN 1 AND 1000),
 work_description text NOT NULL CHECK(length(trim(work_description)) BETWEEN 1 AND 8000),
 submitted_at timestamptz NOT NULL, request_key uuid NOT NULL, request_fingerprint text NOT NULL,
 UNIQUE(employee_id,request_key)
);
CREATE INDEX direct_reports_employee_date ON direct_service_reports(employee_id,service_date DESC,id);
CREATE INDEX direct_reports_date ON direct_service_reports(service_date DESC,id);
CREATE FUNCTION stamp_direct_service_report() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 SELECT name INTO NEW.employee_name FROM employees WHERE id=NEW.employee_id AND active AND role='EMPLOYEE';
 IF NOT FOUND THEN RAISE EXCEPTION 'Active employee required'; END IF;
 NEW.submitted_at=clock_timestamp();
 NEW.service_date=(NEW.submitted_at AT TIME ZONE 'Asia/Kolkata')::date;
 RETURN NEW;
END $$;
CREATE TRIGGER direct_report_identity_time BEFORE INSERT ON direct_service_reports FOR EACH ROW EXECUTE FUNCTION stamp_direct_service_report();
CREATE TRIGGER direct_report_immutable BEFORE UPDATE OR DELETE ON direct_service_reports FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
INSERT INTO schema_migrations(version) VALUES(8);
COMMIT;
