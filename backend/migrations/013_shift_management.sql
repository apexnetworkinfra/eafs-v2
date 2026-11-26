BEGIN;
CREATE TABLE shift_definitions(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),name text NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 150),
 branch_id uuid REFERENCES branches,start_time time NOT NULL,end_time time NOT NULL,overnight boolean NOT NULL DEFAULT false,active boolean NOT NULL DEFAULT true,
 revision integer NOT NULL DEFAULT 1,updated_by uuid NOT NULL REFERENCES employees,change_reason text NOT NULL DEFAULT '',updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK((NOT overnight AND end_time>start_time) OR (overnight AND end_time<=start_time)));
CREATE UNIQUE INDEX shift_name_scope ON shift_definitions(COALESCE(branch_id::text,''),lower(trim(name)));
ALTER TABLE attendance_shift_assignments ADD COLUMN id uuid NOT NULL DEFAULT gen_random_uuid();
ALTER TABLE attendance_shift_assignments ADD CONSTRAINT assignment_identity UNIQUE(id);
ALTER TABLE attendance_shift_assignments ADD COLUMN definition_id uuid REFERENCES shift_definitions;
ALTER TABLE attendance_shift_assignments ADD COLUMN active boolean NOT NULL DEFAULT true;
ALTER TABLE attendance_shift_assignments ADD COLUMN revision integer NOT NULL DEFAULT 1;
ALTER TABLE attendance_shift_assignments ADD COLUMN timezone text;
ALTER TABLE attendance_shift_assignments ADD COLUMN work_off_override boolean NOT NULL DEFAULT false;
ALTER TABLE attendance_shift_assignments ADD COLUMN managed boolean NOT NULL DEFAULT false;
ALTER TABLE attendance_shift_assignments ALTER COLUMN managed SET DEFAULT true;
ALTER TABLE attendance_shift_assignments ADD COLUMN updated_by uuid REFERENCES employees;
ALTER TABLE attendance_shift_assignments ADD COLUMN change_reason text NOT NULL DEFAULT '';
ALTER TABLE attendance_shift_assignments ADD COLUMN updated_at timestamptz NOT NULL DEFAULT clock_timestamp();
CREATE TABLE weekly_off_policies(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),branch_id uuid REFERENCES branches,employee_id uuid REFERENCES employees,
 weekdays integer[] NOT NULL DEFAULT ARRAY[6],effective_from date NOT NULL,effective_until date,active boolean NOT NULL DEFAULT true,
 revision integer NOT NULL DEFAULT 1,updated_by uuid NOT NULL REFERENCES employees,change_reason text NOT NULL DEFAULT '',updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 CHECK(weekdays <@ ARRAY[0,1,2,3,4,5,6]),CHECK(effective_until IS NULL OR effective_until>=effective_from),CHECK(employee_id IS NULL OR branch_id IS NOT NULL));
CREATE TABLE scheduled_holidays(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),name text NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 150),
 holiday_date date NOT NULL,branch_id uuid REFERENCES branches,active boolean NOT NULL DEFAULT true,revision integer NOT NULL DEFAULT 1,
 updated_by uuid NOT NULL REFERENCES employees,change_reason text NOT NULL DEFAULT '',updated_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE UNIQUE INDEX holiday_active_scope ON scheduled_holidays(COALESCE(branch_id::text,''),holiday_date) WHERE active;
CREATE TABLE scheduling_history(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),entity_type text NOT NULL,entity_id uuid NOT NULL,branch_id uuid REFERENCES branches,
 employee_id uuid REFERENCES employees,actor_id uuid NOT NULL REFERENCES employees,changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),previous_value jsonb,current_value jsonb NOT NULL,reason text NOT NULL DEFAULT '');
CREATE TABLE shift_notification_events(seq bigserial UNIQUE,id uuid PRIMARY KEY DEFAULT gen_random_uuid(),employee_id uuid NOT NULL REFERENCES employees,
 event_key text NOT NULL UNIQUE,payload jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX shift_events_employee ON shift_notification_events(employee_id,seq);
CREATE TABLE scheduling_commands(actor_id uuid NOT NULL REFERENCES employees,operation_key uuid NOT NULL,request_hash text NOT NULL,response jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),PRIMARY KEY(actor_id,operation_key));
CREATE FUNCTION scheduling_audit() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE data jsonb; prior jsonb; BEGIN
 data=to_jsonb(NEW);IF NEW.updated_by IS NULL THEN RETURN NEW; END IF;
 prior=CASE WHEN TG_OP='UPDATE' THEN to_jsonb(OLD) ELSE NULL END;
 INSERT INTO scheduling_history(entity_type,entity_id,branch_id,employee_id,actor_id,previous_value,current_value,reason)
 VALUES(TG_TABLE_NAME,NEW.id,NEW.branch_id,(data->>'employee_id')::uuid,NEW.updated_by,prior,data,NEW.change_reason);
 IF TG_TABLE_NAME='attendance_shift_assignments' THEN
 INSERT INTO shift_notification_events(employee_id,event_key,payload) VALUES(NEW.employee_id,'assignment:'||NEW.id||':'||NEW.revision,
 jsonb_build_object('kind',CASE WHEN NEW.active THEN 'SHIFT_CHANGED' ELSE 'SHIFT_CANCELED' END,'assignment_id',NEW.id,'revision',NEW.revision,'date',NEW.attendance_date,'starts_at',NEW.starts_at,'ends_at',NEW.ends_at,'timezone',NEW.timezone,'active',NEW.active)) ON CONFLICT(event_key) DO NOTHING;
 END IF;
 RETURN NEW; END $$;
CREATE TRIGGER shift_definitions_audit AFTER INSERT OR UPDATE ON shift_definitions FOR EACH ROW EXECUTE FUNCTION scheduling_audit();
CREATE TRIGGER shift_assignments_audit AFTER INSERT OR UPDATE ON attendance_shift_assignments FOR EACH ROW EXECUTE FUNCTION scheduling_audit();
CREATE TRIGGER weekly_policies_audit AFTER INSERT OR UPDATE ON weekly_off_policies FOR EACH ROW EXECUTE FUNCTION scheduling_audit();
CREATE TRIGGER scheduled_holidays_audit AFTER INSERT OR UPDATE ON scheduled_holidays FOR EACH ROW EXECUTE FUNCTION scheduling_audit();
CREATE TRIGGER schedule_history_immutable BEFORE UPDATE OR DELETE ON scheduling_history FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER shift_notifications_immutable BEFORE UPDATE OR DELETE ON shift_notification_events FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER schedule_commands_immutable BEFORE UPDATE OR DELETE ON scheduling_commands FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
INSERT INTO schema_migrations(version) VALUES(13);
COMMIT;
