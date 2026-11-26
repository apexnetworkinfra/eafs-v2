BEGIN;
SET LOCAL lock_timeout='5s';
-- Phase 1 (v2): relieving and automatically generated, verifiable documents.
-- Existing uploads (joining_documents), payslips (payroll_payslips) and service
-- reports stay where they are; the document vault reads them in place.

-- Each branch (location) names who signs its letters; set by the Manager in the admin app.
ALTER TABLE branches ADD COLUMN letter_signatory_name text CHECK(letter_signatory_name IS NULL OR length(trim(letter_signatory_name)) BETWEEN 1 AND 150);
ALTER TABLE branches ADD COLUMN letter_signatory_title text CHECK(letter_signatory_title IS NULL OR length(trim(letter_signatory_title)) BETWEEN 1 AND 150);

CREATE TABLE document_sequences(
 kind text NOT NULL CHECK(kind ~ '^[A-Z]{2}$'),
 year integer NOT NULL CHECK(year BETWEEN 2000 AND 2999),
 last_value integer NOT NULL DEFAULT 0 CHECK(last_value>=0),
 PRIMARY KEY(kind,year));

-- Returns e.g. EAF-RL-2026-0001. Row lock on the counter keeps numbers gap-free per kind and year.
CREATE FUNCTION next_document_number(doc_kind text,doc_year integer) RETURNS text LANGUAGE plpgsql AS $$
DECLARE n integer; BEGIN
 INSERT INTO document_sequences(kind,year,last_value) VALUES(doc_kind,doc_year,1)
 ON CONFLICT(kind,year) DO UPDATE SET last_value=document_sequences.last_value+1
 RETURNING last_value INTO n;
 RETURN 'EAF-'||doc_kind||'-'||doc_year::text||'-'||lpad(n::text,4,'0');
END $$;

CREATE TABLE relievings(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 employee_id uuid NOT NULL UNIQUE REFERENCES employees,
 branch_id uuid REFERENCES branches,
 resignation_date date NOT NULL,
 last_working_day date NOT NULL CHECK(last_working_day>=resignation_date),
 reason text NOT NULL CHECK(reason IN ('RESIGNED','CONTRACT_ENDED','TERMINATED')),
 conduct text NOT NULL CHECK(conduct IN ('GOOD','SATISFACTORY','NOT_STATED')),
 internal_remarks text NOT NULL DEFAULT '' CHECK(length(internal_remarks)<=2000),
 checklist jsonb NOT NULL CHECK(jsonb_typeof(checklist)='object'),
 final_salary_status text NOT NULL CHECK(final_salary_status IN ('PAID','NOT_APPLICABLE')),
 confirmed_by uuid NOT NULL REFERENCES employees,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX relievings_branch ON relievings(branch_id,last_working_day DESC);

CREATE TABLE generated_documents(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 employee_id uuid NOT NULL REFERENCES employees,
 branch_id uuid REFERENCES branches,
 kind text NOT NULL CHECK(kind IN ('RELIEVING_LETTER','EXPERIENCE_LETTER')),
 number text NOT NULL UNIQUE,
 issued_on date NOT NULL,
 content bytea NOT NULL CHECK(octet_length(content) BETWEEN 1 AND 8388608),
 sha256 text NOT NULL CHECK(sha256 ~ '^[0-9a-f]{64}$'),
 verify_token text NOT NULL UNIQUE CHECK(length(verify_token) BETWEEN 32 AND 64),
 snapshot jsonb NOT NULL,
 created_by uuid NOT NULL REFERENCES employees,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(employee_id,kind));
CREATE INDEX generated_documents_employee ON generated_documents(employee_id,created_at);

-- Issued letters and exit records are history: never edited or deleted.
CREATE TRIGGER relievings_immutable BEFORE UPDATE OR DELETE ON relievings FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER generated_documents_immutable BEFORE UPDATE OR DELETE ON generated_documents FOR EACH ROW EXECUTE FUNCTION prevent_history_change();

INSERT INTO schema_migrations(version) VALUES(18);
COMMIT;
