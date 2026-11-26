BEGIN;
SET LOCAL lock_timeout='5s';
CREATE TABLE payroll_rates(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,employee_id uuid NOT NULL REFERENCES employees,daily_rate numeric(14,2) NOT NULL CHECK(daily_rate>=0),effective_from date NOT NULL,manager_id uuid NOT NULL REFERENCES employees,reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 2000),created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX payroll_rate_date ON payroll_rates(employee_id,effective_from DESC,seq DESC);
CREATE TABLE payroll_policies(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),seq bigserial UNIQUE,weekly_off_paid boolean NOT NULL,holiday_paid boolean NOT NULL,overlap_confirmed boolean NOT NULL CHECK(overlap_confirmed),effective_from date NOT NULL,manager_id uuid NOT NULL REFERENCES employees,reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 2000),created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE payrolls(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),employee_id uuid NOT NULL REFERENCES employees,period date NOT NULL CHECK(extract(day FROM period)=1),status text NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT','APPROVED','PAID')),revision integer NOT NULL DEFAULT 1,snapshot jsonb NOT NULL,source_hash text NOT NULL,earnings numeric(14,2) NOT NULL CHECK(earnings>=0),adjustments numeric(14,2) NOT NULL DEFAULT 0,final_amount numeric(14,2) CHECK(final_amount>=0),created_by uuid NOT NULL REFERENCES employees,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),approved_by uuid REFERENCES employees,approved_at timestamptz,paid_by uuid REFERENCES employees,paid_at timestamptz,UNIQUE(employee_id,period),CHECK((status='PAID')=(paid_at IS NOT NULL)),CHECK((approved_at IS NULL)=(approved_by IS NULL)),CHECK((paid_at IS NULL)=(paid_by IS NULL)));
CREATE TABLE payroll_adjustments(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),payroll_id uuid NOT NULL REFERENCES payrolls,kind text NOT NULL CHECK(kind IN ('ADDITION','DEDUCTION')),amount numeric(14,2) NOT NULL CHECK(amount>0),reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 2000),manager_id uuid NOT NULL REFERENCES employees,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE payroll_audit(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),payroll_id uuid REFERENCES payrolls,actor_id uuid NOT NULL REFERENCES employees,event text NOT NULL,detail jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE payroll_payslips(payroll_id uuid PRIMARY KEY REFERENCES payrolls,content bytea NOT NULL,sha256 text NOT NULL,snapshot jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE payroll_notifications(id uuid PRIMARY KEY DEFAULT gen_random_uuid(),payroll_id uuid UNIQUE NOT NULL REFERENCES payrolls,employee_id uuid NOT NULL REFERENCES employees,kind text NOT NULL DEFAULT 'PAYSLIP_AVAILABLE',created_at timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE payroll_commands(actor_id uuid NOT NULL REFERENCES employees,operation_key uuid NOT NULL,request_hash text NOT NULL,response jsonb NOT NULL,created_at timestamptz NOT NULL DEFAULT clock_timestamp(),PRIMARY KEY(actor_id,operation_key));
CREATE FUNCTION protect_paid_payroll() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF TG_OP='DELETE' OR OLD.status='PAID' THEN RAISE EXCEPTION 'Payroll history is immutable after Paid and cannot be deleted'; END IF;
 IF (NEW.employee_id,NEW.period) IS DISTINCT FROM (OLD.employee_id,OLD.period) THEN RAISE EXCEPTION 'Payroll identity cannot change'; END IF;
 IF NEW.status='PAID' AND (OLD.status<>'APPROVED' OR NOT EXISTS(SELECT 1 FROM payroll_period_locks l WHERE l.employee_id=NEW.employee_id AND l.period=NEW.period AND l.paid_at IS NOT NULL) OR NOT EXISTS(SELECT 1 FROM payroll_payslips s WHERE s.payroll_id=NEW.id)) THEN RAISE EXCEPTION 'Paid requires approval, lock and immutable payslip'; END IF;
 RETURN NEW; END $$;
CREATE TRIGGER payroll_paid_guard BEFORE UPDATE OR DELETE ON payrolls FOR EACH ROW EXECUTE FUNCTION protect_paid_payroll();
CREATE FUNCTION protect_paid_lock() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF OLD.paid_at IS NOT NULL THEN RAISE EXCEPTION 'Paid payroll period lock is immutable'; END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF; RETURN NEW; END $$;
CREATE TRIGGER paid_period_immutable BEFORE UPDATE OR DELETE ON payroll_period_locks FOR EACH ROW EXECUTE FUNCTION protect_paid_lock();
CREATE FUNCTION protect_payroll_adjustment() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM payrolls WHERE id=NEW.payroll_id AND status='DRAFT' FOR UPDATE) THEN RAISE EXCEPTION 'Adjustments require Draft payroll'; END IF;RETURN NEW; END $$;
CREATE TRIGGER payroll_adjustment_draft BEFORE INSERT ON payroll_adjustments FOR EACH ROW EXECUTE FUNCTION protect_payroll_adjustment();
CREATE TRIGGER payroll_rates_history BEFORE UPDATE OR DELETE ON payroll_rates FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER payroll_policy_history BEFORE UPDATE OR DELETE ON payroll_policies FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER payroll_adjustment_history BEFORE UPDATE OR DELETE ON payroll_adjustments FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER payroll_audit_history BEFORE UPDATE OR DELETE ON payroll_audit FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER payroll_pdf_history BEFORE UPDATE OR DELETE ON payroll_payslips FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER payroll_notification_history BEFORE UPDATE OR DELETE ON payroll_notifications FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
CREATE TRIGGER payroll_command_history BEFORE UPDATE OR DELETE ON payroll_commands FOR EACH ROW EXECUTE FUNCTION immutable_manual_audit();
INSERT INTO schema_migrations(version) VALUES(16);
COMMIT;
