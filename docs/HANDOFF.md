# Handoff: Grazetech Workforce

Steps 1–5 and the Premium v2 phone design are on `main`. Step 6 (leave & corrections) is on
branch `step6-leave-corrections`. Engineering rules: see `/CLAUDE.md`.

## Step 6: leave rules (as built)
- Entitlement per calendar year: CL 12, SL 6, EL 12.
  Balance = entitlement + Manager adjustments − approved days that year.
  Available = balance − pending days (pending counts as used when checking a new request).
- Days counted = working days only: Mon–Sat, excluding Sundays and the employee's branch
  holidays (`scheduled_holidays`, branch or all-branch). No sandwich rule.
  A single-day request may be a half day (FIRST / SECOND) = 0.5.
- Balances are recounted when read, so a holiday added after approval refunds the day, and a
  request crossing 31 Dec is split by calendar year.
- No overlap with another PENDING/APPROVED request of the same employee; never above the
  available balance. CL/EL start today or later; SL may start up to 7 days back (Asia/Kolkata).
- Employee cancels own PENDING. HR/Admin or Manager cancels PENDING or APPROVED (restores balance).
- Reject needs a note; approve note optional. Approver: HR/Admin of the employee's branch, or the
  Manager (any branch). Nobody decides their own request. A Paid salary month locks approving or
  cancelling leave in that month.
- Manager-only balance adjustments (± days in steps of 0.5, with a reason; immutable).
- Only Employee accounts apply for leave for now (HR/Admin and Manager leave: owner question 8).

## Where it shows
- Attendance: approved leave is overlaid at read time in `attendance_management.daily_data`
  (day status `ON_LEAVE`, state `LEAVE`) on working days with no punch, manual entry or
  correction. Dashboard leave count and the employee's calendar use the same source.
- Payroll (`payroll_source.py`): approved CL/SL/EL days with no attendance are paid
  (state `PAID_LEAVE`, 8 h, or 4 h for a half day). A half day of leave on a worked day adds 4 h,
  capped at 8 h. A full-day leave on a day the employee worked anyway pays the work only.
  Months without leave keep exactly the same snapshot (and hash) as before.
- Notifications: SUBMITTED → branch HR/Admin + Manager ("Priya applied for 2 days CL,
  30 Nov–1 Dec"); APPROVED / REJECTED / CANCELLED → the employee. Push title "Leave".

## API (`/api/v1/leave`)
`GET /me/balance?year=` · `GET /employees/{id}/balance?year=` · `GET /preview` ·
`GET /requests` (scoped; status, kind, branch_id, employee_id, start, end, q, offset, limit) ·
`POST /requests` (Idempotency-Key) · `GET /requests/{id}` (with event log) ·
`POST /requests/{id}/approve|reject|cancel` · `GET /calendar?month=YYYY-MM` · `POST /adjustments`.
Corrections reuse `/api/v1/corrections` unchanged.

## Open owner questions (defaults in brackets)
1. EL carry forward, and how many days? [none; Manager can adjust]
2. Balance 0: block or allow Loss of Pay? [block]
3. Sandwich rule off (working days only)? [off]
4. Leave during probation? [allowed]
5. Split leave crossing the year by calendar year? [yes]
6. Holiday added after approval: recalculate and refund? [yes, automatic]
7. Half-day leave on a day with punches: status and payroll? [punches decide status; +4 h paid]
8. Can HR/Admin and the Manager take leave; who approves the Manager's? [employees only for now]
9. Can an employee cancel their own PENDING correction? [not yet built]

## After merge (VPS)
`sudo eafs-update self && sudo eafs-update web && sudo eafs-update backend`
(migration 025 runs on backend update).
