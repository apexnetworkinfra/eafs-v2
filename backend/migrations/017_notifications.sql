BEGIN;
SET LOCAL lock_timeout='5s';
CREATE TABLE notifications(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,recipient_id uuid NOT NULL REFERENCES employees,kind text NOT NULL,reference_id uuid,target text NOT NULL CHECK(target IN ('Attendance','Corrections','Shifts','Tasks','LegacyTasks','Payroll')),audience text NOT NULL CHECK(audience IN ('EMPLOYEE','MANAGEMENT')),branch_id uuid REFERENCES branches,dedup_key text NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),read_at timestamptz,UNIQUE(recipient_id,dedup_key));
CREATE INDEX notifications_recipient_seq ON notifications(recipient_id,seq DESC);
CREATE INDEX notifications_unread ON notifications(recipient_id,seq) WHERE read_at IS NULL;
CREATE FUNCTION notification_history_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' OR (to_jsonb(NEW)-'read_at') IS DISTINCT FROM (to_jsonb(OLD)-'read_at') THEN RAISE EXCEPTION 'Notification history is immutable except read state'; END IF;RETURN NEW;END $$;
CREATE TRIGGER notification_history BEFORE UPDATE OR DELETE ON notifications FOR EACH ROW EXECUTE FUNCTION notification_history_guard();
CREATE FUNCTION notify_user(recipient uuid,event_kind text,reference uuid,navigation text,event_key text,visibility text,scope_branch uuid,stamp timestamptz) RETURNS void LANGUAGE plpgsql AS $$ BEGIN
 INSERT INTO notifications(recipient_id,kind,reference_id,target,dedup_key,audience,branch_id,created_at)
 SELECT e.id,event_kind,reference,navigation,event_key,visibility,scope_branch,stamp FROM employees e WHERE e.id=recipient AND e.active AND
 ((visibility='EMPLOYEE' AND e.role='EMPLOYEE') OR (visibility='MANAGEMENT' AND (e.role='MANAGER' OR e.role='LOCATION_ADMIN' AND e.branch_id=scope_branch))) ON CONFLICT(recipient_id,dedup_key) DO NOTHING;
END $$;
CREATE FUNCTION notification_bridge() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE person record;call record;event_kind text; BEGIN
 IF TG_TABLE_NAME='correction_events' THEN
  event_kind=CASE WHEN NEW.kind='SUBMITTED' THEN CASE WHEN EXISTS(SELECT 1 FROM attendance_correction_requests WHERE id=NEW.request_id AND previous_request_id IS NOT NULL) THEN 'CORRECTION_RESUBMITTED' ELSE 'CORRECTION_REVIEW_REQUIRED' END ELSE 'CORRECTION_'||NEW.kind END;
  PERFORM notify_user(NEW.recipient_id,event_kind,NEW.request_id,'Corrections','correction:'||NEW.event_key,CASE WHEN NEW.kind='SUBMITTED' THEN 'MANAGEMENT' ELSE 'EMPLOYEE' END,NEW.branch_id,NEW.created_at);
 ELSIF TG_TABLE_NAME='shift_notification_events' THEN
  PERFORM notify_user(NEW.employee_id,COALESCE(NEW.payload->>'kind','SHIFT_CHANGED'),(NEW.payload->>'assignment_id')::uuid,'Shifts','shift:'||NEW.event_key,'EMPLOYEE',(SELECT branch_id FROM employees WHERE id=NEW.employee_id),NEW.created_at);
 ELSIF TG_TABLE_NAME='payroll_notifications' THEN
  IF EXISTS(SELECT 1 FROM payrolls WHERE id=NEW.payroll_id AND status='PAID' AND employee_id=NEW.employee_id) THEN
   PERFORM notify_user(NEW.employee_id,'PAYSLIP_AVAILABLE',NEW.payroll_id,'Payroll','payslip:'||NEW.payroll_id,'EMPLOYEE',NULL,NEW.created_at);
  END IF;
 ELSIF TG_TABLE_NAME='simple_service_reports' THEN
  PERFORM notify_user(NEW.employee_id,'SERVICE_REPORT_SUBMITTED',NEW.id,'Tasks','simple:'||NEW.id,'EMPLOYEE',NEW.branch_id,NEW.submitted_at);
  FOR person IN SELECT id FROM employees WHERE active AND (role='MANAGER' OR role='LOCATION_ADMIN' AND branch_id=NEW.branch_id) LOOP
   PERFORM notify_user(person.id,'SERVICE_REPORT_SUBMITTED',NEW.id,'Tasks','simple:'||NEW.id,'MANAGEMENT',NEW.branch_id,NEW.submitted_at);
  END LOOP;
 ELSIF TG_TABLE_NAME='task_events' THEN
  SELECT c.id,COALESCE(c.branch_id,(SELECT min(e.branch_id::text)::uuid FROM assignments a JOIN employees e ON e.id=a.engineer_id WHERE a.call_id=c.id HAVING count(DISTINCT e.branch_id)=1 AND count(*) FILTER(WHERE e.branch_id IS NULL)=0)) AS branch_id,c.original_assigner_id INTO call FROM service_calls c WHERE c.id=NEW.call_id;
  IF NEW.kind='REPORT_SUBMITTED' THEN
   PERFORM notify_user(call.original_assigner_id,'LEGACY_APPROVAL_REQUIRED',NEW.call_id,'LegacyTasks','task:'||NEW.id,'MANAGEMENT',call.branch_id,NEW.created_at);
  ELSE
   IF NEW.kind IN ('CREATED','REASSIGNED','ON_HOLD','WORK_ADDED','REPORT_APPROVED','REPORT_REJECTED','ACCEPTED') THEN
    FOR person IN SELECT DISTINCT e.id FROM assignments a JOIN employees e ON e.id=a.engineer_id WHERE a.call_id=NEW.call_id AND a.ended_at IS NULL AND e.active LOOP
     PERFORM notify_user(person.id,'TASK_'||NEW.kind,NEW.call_id,'LegacyTasks','task:'||NEW.id,'EMPLOYEE',call.branch_id,NEW.created_at);
    END LOOP;
    PERFORM notify_user(call.original_assigner_id,'TASK_'||NEW.kind,NEW.call_id,'LegacyTasks','task:'||NEW.id,'MANAGEMENT',call.branch_id,NEW.created_at);
   END IF;
  END IF;
 END IF;RETURN NEW;END $$;
CREATE TRIGGER correction_notification_bridge AFTER INSERT ON correction_events FOR EACH ROW EXECUTE FUNCTION notification_bridge();
CREATE TRIGGER shift_notification_bridge AFTER INSERT ON shift_notification_events FOR EACH ROW EXECUTE FUNCTION notification_bridge();
CREATE TRIGGER payroll_notification_bridge AFTER INSERT ON payroll_notifications FOR EACH ROW EXECUTE FUNCTION notification_bridge();
CREATE TRIGGER simple_report_notification_bridge AFTER INSERT ON simple_service_reports FOR EACH ROW EXECUTE FUNCTION notification_bridge();
CREATE TRIGGER task_notification_bridge AFTER INSERT ON task_events FOR EACH ROW EXECUTE FUNCTION notification_bridge();
INSERT INTO schema_migrations(version) VALUES(17);
COMMIT;
