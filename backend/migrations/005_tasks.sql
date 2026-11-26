BEGIN;
SET LOCAL lock_timeout = '5s';
-- Additive: existing calls and work remain legacy version 0.
ALTER TABLE service_calls ADD COLUMN workflow_version integer NOT NULL DEFAULT 0;
ALTER TABLE service_calls ALTER COLUMN workflow_version SET DEFAULT 1;
ALTER TABLE work_updates ADD COLUMN workflow_version integer NOT NULL DEFAULT 0;
ALTER TABLE work_updates ALTER COLUMN workflow_version SET DEFAULT 1;
ALTER TABLE work_updates ADD COLUMN engineer_name text;
CREATE TABLE task_events (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), call_id uuid NOT NULL REFERENCES service_calls,
 actor_id uuid NOT NULL REFERENCES employees, kind text NOT NULL, details jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TRIGGER immutable_task_events BEFORE UPDATE OR DELETE ON task_events FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TRIGGER immutable_media BEFORE UPDATE OR DELETE ON media FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TABLE task_commands (
 actor_id uuid NOT NULL REFERENCES employees, operation_key uuid NOT NULL,
 request_hash text NOT NULL, response jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(actor_id,operation_key)
);
CREATE TRIGGER immutable_task_commands BEFORE UPDATE OR DELETE ON task_commands FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
CREATE TABLE task_photo_uploads (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), assignment_id uuid NOT NULL REFERENCES assignments,
 uploader_id uuid NOT NULL REFERENCES employees, storage_key text NOT NULL UNIQUE,
 byte_size bigint NOT NULL CHECK(byte_size BETWEEN 1 AND 10485760),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz NOT NULL DEFAULT (clock_timestamp()+interval '24 hours')
);
CREATE TRIGGER immutable_task_uploads BEFORE UPDATE OR DELETE ON task_photo_uploads FOR EACH ROW EXECUTE FUNCTION prevent_history_change();
ALTER TABLE media ADD COLUMN task_upload_id uuid UNIQUE REFERENCES task_photo_uploads;
CREATE INDEX assignment_engineer_history ON assignments(engineer_id,call_id);
CREATE INDEX work_assignment_time ON work_updates(assignment_id,created_at,id);
CREATE INDEX task_event_call_time ON task_events(call_id,created_at,id);
CREATE FUNCTION protect_assignment_history() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Assignment history is preserved'; END IF;
 IF (NEW.id,NEW.call_id,NEW.engineer_id,NEW.responsibility,NEW.assigned_at)
    IS DISTINCT FROM (OLD.id,OLD.call_id,OLD.engineer_id,OLD.responsibility,OLD.assigned_at)
 OR (OLD.accepted_at IS NOT NULL AND NEW.accepted_at IS DISTINCT FROM OLD.accepted_at)
 OR (OLD.ended_at IS NOT NULL AND NEW IS DISTINCT FROM OLD)
 OR (NEW.accepted_at IS DISTINCT FROM OLD.accepted_at AND NEW.ended_at IS NOT NULL)
 THEN RAISE EXCEPTION 'Assignment history cannot be rewritten'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER assignment_history BEFORE UPDATE OR DELETE ON assignments FOR EACH ROW EXECUTE FUNCTION protect_assignment_history();
CREATE FUNCTION task_lead_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid;
BEGIN
 IF TG_TABLE_NAME='service_calls' THEN target=NEW.id;
 ELSE target=NEW.call_id; END IF;
 IF EXISTS(SELECT 1 FROM service_calls WHERE id=target AND workflow_version=1 AND status IN ('OPEN','ON_HOLD','REWORK'))
 AND (SELECT count(*) FROM assignments WHERE call_id=target AND ended_at IS NULL AND responsibility='LEAD')<>1
 THEN RAISE EXCEPTION 'An unfinished call requires exactly one active lead'; END IF;
 RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER call_lead_guard AFTER INSERT OR UPDATE ON service_calls DEFERRABLE INITIALLY DEFERRED
 FOR EACH ROW EXECUTE FUNCTION task_lead_guard();
CREATE CONSTRAINT TRIGGER assignment_lead_guard AFTER INSERT OR UPDATE ON assignments DEFERRABLE INITIALLY DEFERRED
 FOR EACH ROW EXECUTE FUNCTION task_lead_guard();
CREATE FUNCTION task_identity_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Service history is preserved'; END IF;
 IF (NEW.id,NEW.call_number,NEW.created_at,NEW.workflow_version) IS DISTINCT FROM
    (OLD.id,OLD.call_number,OLD.created_at,OLD.workflow_version)
 THEN RAISE EXCEPTION 'Service call identity is immutable'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER task_identity_guard BEFORE UPDATE OR DELETE ON service_calls FOR EACH ROW EXECUTE FUNCTION task_identity_guard();
CREATE FUNCTION task_work_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.workflow_version<>1 THEN RAISE EXCEPTION 'New work must use current workflow'; END IF;
 IF NOT EXISTS(SELECT 1 FROM assignments a JOIN employees e ON e.id=a.engineer_id
 JOIN service_calls c ON c.id=a.call_id WHERE a.id=NEW.assignment_id AND a.ended_at IS NULL
 AND a.accepted_at IS NOT NULL AND e.active AND e.role='EMPLOYEE' AND c.status IN ('OPEN','ON_HOLD','REWORK'))
 THEN RAISE EXCEPTION 'Active accepted assignment required'; END IF;
 IF length(trim(NEW.work_performed))=0 OR length(trim(NEW.findings))=0
 OR (NEW.on_hold_reason IS NOT NULL AND coalesce(length(trim(NEW.pending_issues)),0)=0)
 THEN RAISE EXCEPTION 'Work, findings and pending issue are required'; END IF;
 NEW.created_at=clock_timestamp();
 SELECT e.name INTO NEW.engineer_name FROM assignments a JOIN employees e ON e.id=a.engineer_id WHERE a.id=NEW.assignment_id;
 RETURN NEW;
END $$;
CREATE TRIGGER task_work_guard BEFORE INSERT ON work_updates FOR EACH ROW EXECUTE FUNCTION task_work_guard();
CREATE FUNCTION task_photo_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.task_upload_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM task_photo_uploads u JOIN work_updates w ON w.id=NEW.work_update_id
 JOIN assignments a ON a.id=w.assignment_id WHERE u.id=NEW.task_upload_id
 AND u.assignment_id=w.assignment_id AND u.uploader_id=NEW.uploader_id AND a.engineer_id=NEW.uploader_id
 AND u.storage_key=NEW.storage_key AND u.byte_size=NEW.byte_size AND NEW.mime_type='image/jpeg'
 AND u.expires_at>clock_timestamp()) THEN RAISE EXCEPTION 'Invalid service photo'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER task_photo_guard BEFORE INSERT ON media FOR EACH ROW EXECUTE FUNCTION task_photo_guard();
CREATE FUNCTION required_work_photo() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NEW.workflow_version=1 AND EXISTS(SELECT 1 FROM assignments a JOIN service_calls c ON c.id=a.call_id
 WHERE a.id=NEW.assignment_id AND c.photos_required)
 AND NOT EXISTS(SELECT 1 FROM media WHERE work_update_id=NEW.id AND task_upload_id IS NOT NULL)
 THEN RAISE EXCEPTION 'Service photo required'; END IF;
 RETURN NEW;
END $$;
CREATE CONSTRAINT TRIGGER required_work_photo AFTER INSERT ON work_updates DEFERRABLE INITIALLY DEFERRED
 FOR EACH ROW EXECUTE FUNCTION required_work_photo();
INSERT INTO schema_migrations(version) VALUES(5);
COMMIT;
