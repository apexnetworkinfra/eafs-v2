BEGIN;
SET LOCAL lock_timeout='5s';
ALTER TABLE service_reports ADD COLUMN workflow_version integer NOT NULL DEFAULT 0;
ALTER TABLE service_reports ALTER COLUMN workflow_version SET DEFAULT 1;
ALTER TABLE report_reviews ADD COLUMN reviewer_name text;
ALTER TABLE delivery_jobs ADD COLUMN managed_version integer NOT NULL DEFAULT 0;
ALTER TABLE delivery_jobs ALTER COLUMN managed_version SET DEFAULT 1;
ALTER TABLE delivery_jobs ADD COLUMN adapter text;
ALTER TABLE delivery_jobs ADD COLUMN attempt_started_at timestamptz;
ALTER TABLE delivery_jobs DROP CONSTRAINT delivery_jobs_status_check;
ALTER TABLE delivery_jobs ADD CONSTRAINT delivery_jobs_status_check CHECK(status IN ('QUEUED','PROCESSING','SENT','FAILED','UNCERTAIN','TEST_STORED','BLOCKED'));
CREATE TABLE report_pdfs (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),report_id uuid NOT NULL UNIQUE REFERENCES service_reports,
 storage_key text NOT NULL UNIQUE,sha256 text NOT NULL,byte_size bigint NOT NULL CHECK(byte_size>0),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE delivery_attempt_events (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, job_id uuid NOT NULL REFERENCES delivery_jobs,
 attempt integer NOT NULL CHECK(attempt>0),kind text NOT NULL,details jsonb NOT NULL DEFAULT '{}',
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),UNIQUE(job_id,attempt,kind)
);
CREATE TRIGGER immutable_report_pdfs BEFORE UPDATE OR DELETE ON report_pdfs FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER immutable_delivery_events BEFORE UPDATE OR DELETE ON delivery_attempt_events FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE FUNCTION final_report_gate() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.workflow_version<>1 OR NOT EXISTS(SELECT 1 FROM assignments a JOIN employees e ON e.id=a.engineer_id
 JOIN service_calls c ON c.id=a.call_id WHERE a.id=NEW.lead_assignment_id AND a.call_id=NEW.call_id
 AND a.responsibility='LEAD' AND a.ended_at IS NULL AND a.accepted_at IS NOT NULL AND e.active
 AND e.role='EMPLOYEE' AND c.status IN ('OPEN','ON_HOLD','REWORK'))
 THEN RAISE EXCEPTION 'Current accepted lead and open call required'; END IF;
 NEW.submitted_at=clock_timestamp();RETURN NEW;
END $$;
CREATE TRIGGER final_report_gate BEFORE INSERT ON service_reports FOR EACH ROW EXECUTE FUNCTION final_report_gate();
CREATE FUNCTION submitted_report_state() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 UPDATE service_calls SET status='PENDING_APPROVAL' WHERE id=NEW.call_id;RETURN NEW;
END $$;
CREATE TRIGGER submitted_report_state AFTER INSERT ON service_reports FOR EACH ROW EXECUTE FUNCTION submitted_report_state();
CREATE FUNCTION review_state_gate() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM service_reports r JOIN service_calls c ON c.id=r.call_id
 WHERE r.id=NEW.report_id AND r.workflow_version=1 AND c.status='PENDING_APPROVAL'
 AND r.version=(SELECT max(version) FROM service_reports WHERE call_id=c.id))
 THEN RAISE EXCEPTION 'Only the latest pending report may be reviewed'; END IF;
 SELECT name INTO NEW.reviewer_name FROM employees WHERE id=NEW.reviewer_id;
 NEW.reviewed_at=clock_timestamp();RETURN NEW;
END $$;
CREATE TRIGGER review_state_gate BEFORE INSERT ON report_reviews FOR EACH ROW EXECUTE FUNCTION review_state_gate();
CREATE FUNCTION review_result() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 UPDATE service_calls SET status=CASE WHEN NEW.decision='APPROVED' THEN 'CLOSED' ELSE 'REWORK' END
 WHERE id=(SELECT call_id FROM service_reports WHERE id=NEW.report_id);
 IF NEW.decision='APPROVED' THEN INSERT INTO delivery_jobs(review_id) VALUES(NEW.id); END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER review_result AFTER INSERT ON report_reviews FOR EACH ROW EXECUTE FUNCTION review_result();
CREATE FUNCTION approved_pdf_gate() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM report_reviews WHERE report_id=NEW.report_id AND decision='APPROVED')
 THEN RAISE EXCEPTION 'PDF requires approved report'; END IF;RETURN NEW;
END $$;
CREATE TRIGGER approved_pdf_gate BEFORE INSERT ON report_pdfs FOR EACH ROW EXECUTE FUNCTION approved_pdf_gate();
CREATE FUNCTION approved_delivery_gate() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.managed_version=1 AND NOT EXISTS(SELECT 1 FROM report_reviews WHERE id=NEW.review_id AND decision='APPROVED')
 THEN RAISE EXCEPTION 'Delivery requires approval'; END IF;
 IF TG_OP='UPDATE' AND OLD.managed_version=1 AND
 ((NEW.id,NEW.review_id,NEW.managed_version) IS DISTINCT FROM (OLD.id,OLD.review_id,OLD.managed_version)
 OR (OLD.status IN ('SENT','TEST_STORED','UNCERTAIN','BLOCKED') AND NEW IS DISTINCT FROM OLD))
 THEN RAISE EXCEPTION 'Terminal delivery requires offline reconciliation; do not resend'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER approved_delivery_gate BEFORE INSERT OR UPDATE ON delivery_jobs FOR EACH ROW EXECUTE FUNCTION approved_delivery_gate();
INSERT INTO schema_migrations(version) VALUES(6);
COMMIT;
