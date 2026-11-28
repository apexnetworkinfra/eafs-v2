BEGIN;
SET LOCAL lock_timeout='5s';
-- Birthdays: set by HR/Admin; used for automatic wishes and the team celebration card.
ALTER TABLE employees ADD COLUMN date_of_birth date CHECK(date_of_birth IS NULL OR date_of_birth BETWEEN DATE '1940-01-01' AND DATE '2015-12-31');
-- Announcements for everyone (branch_id NULL) or one branch. Removal is a soft delete so history stays.
CREATE TABLE announcements(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 category text NOT NULL CHECK(category IN ('GENERAL','HOLIDAY','POLICY','EVENT','URGENT')),
 title text NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 150),
 body text NOT NULL DEFAULT '' CHECK(length(body)<=4000),
 branch_id uuid REFERENCES branches,
 pinned boolean NOT NULL DEFAULT false,
 holiday_id uuid REFERENCES scheduled_holidays,
 created_by uuid NOT NULL REFERENCES employees,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 expires_at timestamptz,
 removed_at timestamptz,
 removed_by uuid REFERENCES employees,
 CHECK(expires_at IS NULL OR expires_at>created_at),
 CHECK((removed_at IS NULL)=(removed_by IS NULL)));
CREATE INDEX announcements_feed ON announcements(created_at DESC) WHERE removed_at IS NULL;
CREATE FUNCTION announcement_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' OR OLD.removed_at IS NOT NULL OR (to_jsonb(NEW)-'removed_at'-'removed_by'-'pinned') IS DISTINCT FROM (to_jsonb(OLD)-'removed_at'-'removed_by'-'pinned') THEN
  RAISE EXCEPTION 'Announcements can only be pinned or removed';
 END IF;RETURN NEW;END $$;
CREATE TRIGGER announcement_history BEFORE UPDATE OR DELETE ON announcements FOR EACH ROW EXECUTE FUNCTION announcement_guard();
ALTER TABLE notifications DROP CONSTRAINT notifications_target_check;
ALTER TABLE notifications ADD CONSTRAINT notifications_target_check CHECK(target IN ('Attendance','Corrections','Shifts','Tasks','LegacyTasks','Payroll','Announcements','Celebrations'));
INSERT INTO schema_migrations(version) VALUES(22);
COMMIT;
