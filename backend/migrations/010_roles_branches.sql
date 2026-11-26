BEGIN;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF (SELECT count(*) FROM employees WHERE role='ADMIN')>1 THEN
  RAISE EXCEPTION 'Multiple legacy administrators require explicit Manager/branch reconciliation; no rows changed';
 END IF;
END $$;
ALTER TABLE employees DROP CONSTRAINT employees_role_check;
UPDATE employees SET role='MANAGER' WHERE role='ADMIN';
ALTER TABLE employees ADD CONSTRAINT employees_role_check CHECK(role IN ('MANAGER','LOCATION_ADMIN','EMPLOYEE'));
CREATE UNIQUE INDEX one_primary_manager ON employees(role) WHERE role='MANAGER';
CREATE TABLE branches(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),name text NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 200),
 address text CHECK(length(address)<=1000),active boolean NOT NULL DEFAULT true,
 created_by uuid NOT NULL REFERENCES employees,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE UNIQUE INDEX branch_name_unique ON branches(lower(trim(name)));
ALTER TABLE employees ADD COLUMN branch_id uuid REFERENCES branches;
ALTER TABLE employees ADD COLUMN employee_code text UNIQUE CHECK(employee_code IS NULL OR employee_code ~ '^[A-Z0-9][A-Z0-9_-]{1,49}$');
CREATE UNIQUE INDEX one_location_admin_per_branch ON employees(branch_id) WHERE role='LOCATION_ADMIN';
ALTER TABLE employees ADD CONSTRAINT location_admin_branch_required CHECK(role<>'LOCATION_ADMIN' OR branch_id IS NOT NULL);
ALTER TABLE employees ADD CONSTRAINT manager_all_branches CHECK(role<>'MANAGER' OR branch_id IS NULL);
CREATE TABLE legacy_branch_review(
 employee_id uuid PRIMARY KEY REFERENCES employees,legacy_name text,reason text NOT NULL,
 resolved_branch_id uuid REFERENCES branches,resolved_at timestamptz);
INSERT INTO legacy_branch_review(employee_id,legacy_name,reason)
 SELECT e.id,e.home_branch,CASE WHEN e.home_branch IS NULL OR trim(e.home_branch)='' THEN 'MISSING'
 WHEN (SELECT count(DISTINCT x.home_branch) FROM employees x WHERE lower(trim(x.home_branch))=lower(trim(e.home_branch)))>1 THEN 'AMBIGUOUS_NORMALIZED_NAMES'
 ELSE 'MANAGER_CONFIRMATION_REQUIRED' END FROM employees e WHERE role='EMPLOYEE';
CREATE INDEX employees_branch ON employees(branch_id,role,active);
ALTER TABLE attendance ADD COLUMN branch_id uuid REFERENCES branches;
ALTER TABLE direct_service_reports ADD COLUMN branch_id uuid REFERENCES branches;
ALTER TABLE service_calls ADD COLUMN branch_id uuid REFERENCES branches;
CREATE FUNCTION stamp_employee_branch() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 SELECT branch_id INTO NEW.branch_id FROM employees WHERE id=NEW.employee_id;
 RETURN NEW;
END $$;
CREATE TRIGGER attendance_branch BEFORE INSERT ON attendance FOR EACH ROW EXECUTE FUNCTION stamp_employee_branch();
CREATE TRIGGER direct_report_branch BEFORE INSERT ON direct_service_reports FOR EACH ROW EXECUTE FUNCTION stamp_employee_branch();
CREATE OR REPLACE FUNCTION enforce_original_assigner() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM service_reports r JOIN service_calls c ON c.id=r.call_id
 JOIN employees e ON e.id=NEW.reviewer_id WHERE r.id=NEW.report_id AND c.original_assigner_id=NEW.reviewer_id
 AND e.role IN ('MANAGER','LOCATION_ADMIN') AND e.active) THEN
 RAISE EXCEPTION 'Only original task assigner may approve or reject'; END IF;
 RETURN NEW;
END $$;
INSERT INTO schema_migrations(version) VALUES(10);
COMMIT;
