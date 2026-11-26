BEGIN;
CREATE SEQUENCE permanent_employee_number;
ALTER TABLE employees ADD COLUMN must_change_password boolean NOT NULL DEFAULT false;
CREATE TABLE joining_records (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), employee_id uuid UNIQUE REFERENCES employees,
 branch_id uuid REFERENCES branches, status text NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT','COMPLETE')),
 name text NOT NULL DEFAULT '',email text NOT NULL DEFAULT '', encrypted_profile bytea NOT NULL,
 created_by uuid NOT NULL REFERENCES employees,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((status='DRAFT' AND employee_id IS NULL) OR (status='COMPLETE' AND employee_id IS NOT NULL)));
CREATE INDEX joining_branch_status ON joining_records(branch_id,status,updated_at);
CREATE TABLE joining_documents (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),joining_id uuid NOT NULL REFERENCES joining_records,
 kind text NOT NULL CHECK(kind IN ('PHOTO','RESUME','EDUCATION','EXPERIENCE','OTHER')),
 mime text NOT NULL CHECK(mime IN ('image/jpeg','application/pdf')),encrypted_content bytea NOT NULL,
 byte_size integer NOT NULL CHECK(byte_size BETWEEN 1 AND 5242880),uploaded_by uuid NOT NULL REFERENCES employees,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX joining_photo_history ON joining_documents(joining_id) WHERE kind='PHOTO';
CREATE FUNCTION protect_employee_code() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF OLD.employee_code IS NOT NULL AND NEW.employee_code IS DISTINCT FROM OLD.employee_code THEN
 RAISE EXCEPTION 'Permanent Employee ID cannot be changed'; END IF; RETURN NEW; END $$;
CREATE TRIGGER permanent_employee_code BEFORE UPDATE ON employees FOR EACH ROW EXECUTE FUNCTION protect_employee_code();
INSERT INTO schema_migrations(version) VALUES(11);
COMMIT;
