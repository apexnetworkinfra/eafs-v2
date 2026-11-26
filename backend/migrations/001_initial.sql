BEGIN;
CREATE TABLE schema_migrations(version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE employees (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email text NOT NULL, name text NOT NULL,
 password_hash text NOT NULL, role text NOT NULL CHECK(role IN ('ADMIN','EMPLOYEE')),
 active boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX employee_email_unique ON employees(lower(email));
CREATE TABLE attendance (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), employee_id uuid NOT NULL REFERENCES employees(id),
 punched_in_at timestamptz NOT NULL DEFAULT now(), punched_out_at timestamptz,
 selfie_storage_key text NOT NULL,
 in_lat numeric NOT NULL CHECK(in_lat BETWEEN -90 AND 90), in_lon numeric NOT NULL CHECK(in_lon BETWEEN -180 AND 180),
 out_lat numeric CHECK(out_lat BETWEEN -90 AND 90), out_lon numeric CHECK(out_lon BETWEEN -180 AND 180),
 CHECK(punched_out_at IS NULL OR (punched_out_at >= punched_in_at AND out_lat IS NOT NULL AND out_lon IS NOT NULL))
);
CREATE UNIQUE INDEX one_open_attendance ON attendance(employee_id) WHERE punched_out_at IS NULL;
CREATE TABLE duty_reports (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), attendance_id uuid NOT NULL UNIQUE REFERENCES attendance(id),
 hospital_branch text NOT NULL, employee_name text NOT NULL, assigned_work text NOT NULL,
 activity_counts jsonb NOT NULL CHECK(jsonb_typeof(activity_counts) = 'object'),
 ip_files integer NOT NULL CHECK(ip_files>=0), ip_pages integer NOT NULL CHECK(ip_pages>=0),
 op_files integer NOT NULL CHECK(op_files>=0), op_pages integer NOT NULL CHECK(op_pages>=0), remarks text NOT NULL DEFAULT '',
 submitted_at timestamptz NOT NULL DEFAULT now()
);
CREATE FUNCTION enforce_duty_report() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.punched_out_at IS NOT NULL AND NOT EXISTS(SELECT 1 FROM duty_reports WHERE attendance_id=NEW.id) THEN
 RAISE EXCEPTION 'Daily Duty Report required before Punch Out'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER attendance_duty_gate BEFORE INSERT OR UPDATE ON attendance FOR EACH ROW EXECUTE FUNCTION enforce_duty_report();
CREATE SEQUENCE service_call_number;
CREATE TABLE service_calls (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), call_number text NOT NULL UNIQUE DEFAULT ('SC-' || nextval('service_call_number')),
 original_assigner_id uuid NOT NULL REFERENCES employees(id), hospital_site text NOT NULL, customer_name text NOT NULL,
 customer_email text NOT NULL, issue text NOT NULL, priority text NOT NULL CHECK(priority IN ('LOW','NORMAL','HIGH','URGENT')),
 assignment_date date NOT NULL, photos_required boolean NOT NULL,
 status text NOT NULL DEFAULT 'OPEN' CHECK(status IN ('OPEN','ON_HOLD','PENDING_APPROVAL','REWORK','CLOSED')),
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE assignments (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), call_id uuid NOT NULL REFERENCES service_calls(id),
 engineer_id uuid NOT NULL REFERENCES employees(id), responsibility text NOT NULL CHECK(responsibility IN ('LEAD','SUPPORT')),
 assigned_at timestamptz NOT NULL DEFAULT now(), accepted_at timestamptz, ended_at timestamptz,
 CHECK(accepted_at IS NULL OR accepted_at>=assigned_at), CHECK(ended_at IS NULL OR ended_at>=assigned_at)
);
CREATE UNIQUE INDEX active_engineer_once ON assignments(call_id,engineer_id) WHERE ended_at IS NULL;
CREATE UNIQUE INDEX one_active_lead ON assignments(call_id) WHERE ended_at IS NULL AND responsibility='LEAD';
CREATE TABLE work_updates (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), assignment_id uuid NOT NULL REFERENCES assignments(id),
 work_performed text NOT NULL, findings text NOT NULL, remarks text NOT NULL DEFAULT '', pending_issues text,
 on_hold_reason text CHECK(on_hold_reason IS NULL OR length(trim(on_hold_reason))>0), created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE service_reports (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), call_id uuid NOT NULL REFERENCES service_calls(id),
 lead_assignment_id uuid NOT NULL REFERENCES assignments(id), version integer NOT NULL CHECK(version>0),
 content jsonb NOT NULL, submitted_at timestamptz NOT NULL DEFAULT now(), UNIQUE(call_id,version)
);
CREATE TABLE report_reviews (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), report_id uuid NOT NULL UNIQUE REFERENCES service_reports(id),
 reviewer_id uuid NOT NULL REFERENCES employees(id), decision text NOT NULL CHECK(decision IN ('APPROVED','REJECTED')),
 remarks text NOT NULL, reviewed_at timestamptz NOT NULL DEFAULT now(), CHECK(decision!='REJECTED' OR length(trim(remarks))>0)
);
CREATE FUNCTION enforce_original_assigner() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM service_reports r JOIN service_calls c ON c.id=r.call_id
 JOIN employees e ON e.id=NEW.reviewer_id WHERE r.id=NEW.report_id AND c.original_assigner_id=NEW.reviewer_id AND e.role='ADMIN' AND e.active) THEN
 RAISE EXCEPTION 'Only original admin assigner may review'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER original_assigner_review BEFORE INSERT ON report_reviews FOR EACH ROW EXECUTE FUNCTION enforce_original_assigner();
CREATE TABLE media (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), uploader_id uuid NOT NULL REFERENCES employees(id),
 work_update_id uuid REFERENCES work_updates(id), report_id uuid REFERENCES service_reports(id),
 storage_key text NOT NULL UNIQUE, mime_type text NOT NULL CHECK(mime_type IN ('image/jpeg','image/png')),
 byte_size bigint NOT NULL CHECK(byte_size BETWEEN 1 AND 10485760), created_at timestamptz NOT NULL DEFAULT now(),
 CHECK(num_nonnulls(work_update_id,report_id)=1)
);
CREATE TABLE delivery_jobs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), review_id uuid NOT NULL UNIQUE REFERENCES report_reviews(id),
 status text NOT NULL DEFAULT 'QUEUED' CHECK(status IN ('QUEUED','PROCESSING','SENT','FAILED','UNCERTAIN')),
 attempts integer NOT NULL DEFAULT 0, next_attempt_at timestamptz NOT NULL DEFAULT now(),
 provider_message_id text, pdf_storage_key text, last_error text, sent_at timestamptz
);
CREATE TABLE audit_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, actor_id uuid REFERENCES employees(id),
 action text NOT NULL, entity_id uuid NOT NULL, details jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now()
);
CREATE FUNCTION prevent_history_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'Historical records are append only'; END $$;
CREATE TRIGGER immutable_reports BEFORE UPDATE OR DELETE ON service_reports FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER immutable_reviews BEFORE UPDATE OR DELETE ON report_reviews FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER immutable_updates BEFORE UPDATE OR DELETE ON work_updates FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER immutable_audit BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE FUNCTION preserve_assigner() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.original_assigner_id<>OLD.original_assigner_id THEN RAISE EXCEPTION 'Original assigner cannot change'; END IF; RETURN NEW; END $$;
CREATE TRIGGER immutable_assigner BEFORE UPDATE ON service_calls FOR EACH ROW EXECUTE FUNCTION preserve_assigner();
INSERT INTO schema_migrations(version) VALUES (1);
COMMIT;
