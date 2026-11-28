# Handoff: Grazetech Workforce

Steps 1–5 and the Premium v2 phone design are on `main`. Step 6 (leave & corrections) is on
branch `step6-leave-corrections`. Engineering rules: see `/CLAUDE.md`.

## Step 6: leave rules (as built, owner answers 28 Nov 2026)
- Entitlement per calendar year: CL 12, SL 6, EL 12.
  Balance = entitlement + Manager adjustments (+ EL carried forward) − approved days that year.
  Available = balance − pending days (pending counts as used when checking a new request).
- EL carry forward: up to 6 days of last year's available EL move into the next year; the rest
  lapses. (Counted from 2026, the first year with leave records.)
- Balance 0: apply as **LOP (Loss of Pay)**, which has no balance and is unpaid in salary. A CL/SL/EL
  request above the balance is refused with a message pointing to LOP.
- Days counted = working days only: Mon–Sat, excluding Sundays and the employee's branch holidays
  (`scheduled_holidays`, branch or all-branch). No sandwich rule. A single day may be a half day
  (FIRST / SECOND) = 0.5.
- No probation rule (owner: not required).
- Balances are recounted when read, so a holiday added after approval gives the day back, and a
  request crossing 31 Dec is split by calendar year.
- No overlap with another PENDING/APPROVED request; CL/EL start today or later; SL may start up to
  7 days back (Asia/Kolkata).
- Who applies and who approves:
  - Employee → HR/Admin of their branch or the Manager.
  - HR/Admin → the Manager only.
  - Manager → approved automatically when applied, logged (event + audit `LEAVE_AUTO_APPROVED`).
  - Nobody decides their own request.
- Cancel: anyone cancels their own PENDING request; the Manager can also cancel their own approved
  leave; otherwise the approver cancels approved leave (restores balance). Reject needs a note.
- A Paid salary month locks approving or cancelling leave in that month.
- Manager-only balance adjustments (± days in steps of 0.5, with a reason; immutable; not their own).
- Corrections: employees cannot cancel their own pending correction (owner: no).

## Where it shows
- Attendance: approved leave is overlaid at read time in `attendance_management.daily_data`
  (day status `ON_LEAVE`, state `LEAVE`) on working days with no punch, manual entry or
  correction. Dashboard leave count and the employee's calendar use the same source.
- Payroll (`payroll_source.py`), on working days with no attendance: CL/SL/EL are paid
  (`PAID_LEAVE`, 8 h, 4 h for a half day); LOP is unpaid (`LEAVE`, 0). When the day has punches,
  the punches decide status and pay and the leave adds nothing. Months without leave keep exactly
  the same snapshot (and hash) as before; months with leave add `paid_leave_days` and `lop_days`.
- Notifications: employee request → branch HR/Admin + Manager ("Priya applied for 2 days CL,
  30 Nov–1 Dec"); HR/Admin request → Manager; decisions → the requester. Push title "Leave".

## API (`/api/v1/leave`)
`GET /me/balance?year=` · `GET /employees/{id}/balance?year=` · `GET /preview` ·
`GET /requests` (scoped; status, kind, branch_id, employee_id, start, end, q, offset, limit) ·
`POST /requests` (Idempotency-Key) · `GET /requests/{id}` (with event log) ·
`POST /requests/{id}/approve|reject|cancel` (kinds CL, SL, EL, LOP) · `GET /calendar?month=YYYY-MM` · `POST /adjustments`.
Corrections reuse `/api/v1/corrections` unchanged.

## Owner answers
All nine Step 6 questions are answered; the rules above follow them.

## After merge (VPS)
`sudo eafs-update self && sudo eafs-update web && sudo eafs-update backend`
(migration 025 runs on backend update).
