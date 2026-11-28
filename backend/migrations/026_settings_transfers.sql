BEGIN;
SET LOCAL lock_timeout='5s';
-- Step 7: company settings in the database, yearly leave numbers, branch transfers. Additive only.
CREATE TABLE app_settings(key text PRIMARY KEY CHECK(key IN ('company','attendance')),value jsonb NOT NULL,
 updated_by uuid NOT NULL REFERENCES employees,updated_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE app_settings_history(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,key text NOT NULL,
 old_value jsonb,new_value jsonb NOT NULL,changed_by uuid NOT NULL REFERENCES employees,changed_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TRIGGER app_settings_history_immutable BEFORE UPDATE OR DELETE ON app_settings_history FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
-- Company logo for PDFs (PNG/JPEG, at most 1 MB). One row.
CREATE TABLE company_logo(id integer PRIMARY KEY CHECK(id=1),content bytea NOT NULL CHECK(octet_length(content) BETWEEN 1 AND 1048576),
 mime text NOT NULL CHECK(mime IN ('image/png','image/jpeg')),sha256 text NOT NULL,updated_by uuid NOT NULL REFERENCES employees,
 updated_at timestamptz NOT NULL DEFAULT clock_timestamp());
-- Leave numbers apply from a calendar year onwards; the latest row with from_year <= year wins.
CREATE TABLE leave_policies(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,from_year integer NOT NULL CHECK(from_year BETWEEN 2000 AND 2100),
 cl numeric(4,1) NOT NULL CHECK(cl BETWEEN 0 AND 365),sl numeric(4,1) NOT NULL CHECK(sl BETWEEN 0 AND 365),el numeric(4,1) NOT NULL CHECK(el BETWEEN 0 AND 365),
 el_carry_max numeric(4,1) NOT NULL CHECK(el_carry_max BETWEEN 0 AND 365),created_by uuid NOT NULL REFERENCES employees,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TRIGGER leave_policies_immutable BEFORE UPDATE OR DELETE ON leave_policies FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
-- Branch transfers: history is kept; the employee's branch changes on the effective date.
CREATE TABLE branch_transfers(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,employee_id uuid NOT NULL REFERENCES employees,
 from_branch_id uuid NOT NULL REFERENCES branches,to_branch_id uuid NOT NULL REFERENCES branches,effective_from date NOT NULL,
 reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 1000),created_by uuid NOT NULL REFERENCES employees,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),applied_at timestamptz,cancelled_at timestamptz,cancelled_by uuid REFERENCES employees,
 CHECK(from_branch_id<>to_branch_id),CHECK((cancelled_at IS NULL)=(cancelled_by IS NULL)),CHECK(applied_at IS NULL OR cancelled_at IS NULL));
CREATE UNIQUE INDEX one_transfer_per_day ON branch_transfers(employee_id,effective_from) WHERE cancelled_at IS NULL;
CREATE INDEX branch_transfers_due ON branch_transfers(effective_from) WHERE applied_at IS NULL AND cancelled_at IS NULL;
-- A transfer row only ever gets applied_at (once) or is cancelled before it applies; nothing else changes.
CREATE FUNCTION protect_branch_transfer() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Transfer history cannot be deleted'; END IF;
 IF (to_jsonb(NEW)-ARRAY['applied_at','cancelled_at','cancelled_by']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['applied_at','cancelled_at','cancelled_by'])
  OR OLD.applied_at IS NOT NULL OR OLD.cancelled_at IS NOT NULL THEN RAISE EXCEPTION 'Transfer history is append only'; END IF;
 RETURN NEW; END $$;
CREATE TRIGGER branch_transfer_history BEFORE UPDATE OR DELETE ON branch_transfers FOR EACH ROW EXECUTE FUNCTION protect_branch_transfer();
INSERT INTO schema_migrations(version) VALUES(26);
COMMIT;
