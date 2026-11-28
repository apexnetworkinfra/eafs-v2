BEGIN;
SET LOCAL lock_timeout='5s';
-- Final round: expense claims (reimbursed through salary) and face match on punch-in (review flag only).
-- Additive only. Bills, reference photos and face signatures are stored encrypted by the application.
CREATE TABLE expense_claims(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),employee_id uuid NOT NULL REFERENCES employees,branch_id uuid REFERENCES branches,
 claim_date date NOT NULL,category text NOT NULL CHECK(category IN ('TRAVEL','FUEL','FOOD','LODGING','PARTS','OTHER')),
 amount numeric(10,2) NOT NULL CHECK(amount>0 AND amount<=1000000),note text NOT NULL DEFAULT '' CHECK(length(note)<=1000),
 bill_mime text NOT NULL CHECK(bill_mime IN ('image/jpeg','application/pdf')),bill_content bytea NOT NULL,bill_sha256 text NOT NULL,
 over_limit boolean NOT NULL DEFAULT false,status text NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
 request_key uuid NOT NULL,fingerprint text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),UNIQUE(employee_id,request_key));
CREATE INDEX expense_claims_employee_date ON expense_claims(employee_id,claim_date);
CREATE INDEX expense_claims_status_branch ON expense_claims(status,branch_id,created_at DESC);
CREATE FUNCTION protect_expense_claim() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Expense history cannot be deleted'; END IF;
 IF (to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') OR OLD.status<>'PENDING' OR NEW.status NOT IN ('APPROVED','REJECTED','CANCELLED') THEN RAISE EXCEPTION 'Only one decision on a pending claim is allowed'; END IF;
 RETURN NEW; END $$;
CREATE TRIGGER expense_claim_history BEFORE UPDATE OR DELETE ON expense_claims FOR EACH ROW EXECUTE FUNCTION protect_expense_claim();
CREATE TABLE expense_claim_events(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,claim_id uuid NOT NULL REFERENCES expense_claims,
 kind text NOT NULL CHECK(kind IN ('SUBMITTED','APPROVED','REJECTED','CANCELLED')),actor_id uuid NOT NULL REFERENCES employees,actor_role text NOT NULL,
 note text NOT NULL DEFAULT '' CHECK(length(note)<=1000),created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX expense_claim_events_claim ON expense_claim_events(claim_id,seq);
CREATE TRIGGER expense_claim_events_immutable BEFORE UPDATE OR DELETE ON expense_claim_events FOR EACH ROW EXECUTE FUNCTION prevent_history_change();

-- Face match. Consent history is kept; reference + signature are deleted on withdrawal or relieving.
CREATE TABLE face_consents(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),employee_id uuid NOT NULL REFERENCES employees,notice_version text NOT NULL,
 consented_at timestamptz NOT NULL DEFAULT clock_timestamp(),withdrawn_at timestamptz,withdrawn_reason text);
CREATE UNIQUE INDEX one_active_face_consent ON face_consents(employee_id) WHERE withdrawn_at IS NULL;
CREATE TABLE face_references(employee_id uuid PRIMARY KEY REFERENCES employees,source text NOT NULL CHECK(source IN ('JOINING','SELF')),
 encrypted_photo bytea NOT NULL,encrypted_signature bytea,status text NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','READY','NO_FACE')),
 created_by uuid NOT NULL REFERENCES employees,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE face_checks(attendance_id uuid PRIMARY KEY REFERENCES attendance,employee_id uuid NOT NULL REFERENCES employees,
 result text NOT NULL CHECK(result IN ('MATCH','MISMATCH','NO_FACE')),score real,threshold real,checked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 reviewed_by uuid REFERENCES employees,reviewed_at timestamptz,review_note text,CHECK((reviewed_at IS NULL)=(reviewed_by IS NULL)));
CREATE FUNCTION protect_face_check() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Face check history cannot be deleted'; END IF;
 IF (to_jsonb(NEW)-ARRAY['reviewed_by','reviewed_at','review_note']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['reviewed_by','reviewed_at','review_note']) OR OLD.reviewed_at IS NOT NULL THEN RAISE EXCEPTION 'A face check can only be marked reviewed once'; END IF;
 RETURN NEW; END $$;
CREATE TRIGGER face_check_history BEFORE UPDATE OR DELETE ON face_checks FOR EACH ROW EXECUTE FUNCTION protect_face_check();

ALTER TABLE app_settings DROP CONSTRAINT app_settings_key_check;
ALTER TABLE app_settings ADD CONSTRAINT app_settings_key_check CHECK(key IN ('company','attendance','expenses','face'));
ALTER TABLE notifications DROP CONSTRAINT notifications_target_check;
ALTER TABLE notifications ADD CONSTRAINT notifications_target_check CHECK(target IN ('Attendance','Corrections','Shifts','Tasks','LegacyTasks','Payroll','Announcements','Celebrations','Leave','Expenses'));
INSERT INTO schema_migrations(version) VALUES(27);
COMMIT;
