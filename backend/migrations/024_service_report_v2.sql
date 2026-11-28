BEGIN;
SET LOCAL lock_timeout='5s';
-- Service report v2 (universal one-page format). Old reports keep form_version 1 and print as before.
ALTER TABLE simple_service_reports
 ADD COLUMN form_version smallint NOT NULL DEFAULT 1 CHECK(form_version IN (1,2)),
 ADD COLUMN details jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(details)='object' AND length(details::text)<=20000),
 ADD COLUMN branch_address text NOT NULL DEFAULT '';
-- Customer-signed paper copy, scanned by the engineer. Kept forever under the engineer's name and ID.
CREATE TABLE simple_service_report_scans(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 report_id uuid NOT NULL REFERENCES simple_service_reports,
 employee_id uuid NOT NULL REFERENCES employees,
 file_name text NOT NULL CHECK(length(file_name) BETWEEN 5 AND 200),
 mime text NOT NULL CHECK(mime IN ('image/jpeg','application/pdf')),
 content bytea NOT NULL CHECK(octet_length(content) BETWEEN 1 AND 5242880),
 sha256 text NOT NULL,
 uploaded_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX service_report_scans_report ON simple_service_report_scans(report_id,uploaded_at);
CREATE TRIGGER service_report_scans_immutable BEFORE UPDATE OR DELETE ON simple_service_report_scans FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
INSERT INTO schema_migrations(version) VALUES(24);
COMMIT;
