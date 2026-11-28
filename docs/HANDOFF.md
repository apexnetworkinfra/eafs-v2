# Handoff: Grazetech Workforce

Steps 1–5 and the Premium v2 phone design are on `main`. Step 6 (leave & corrections) is PR #10
(`step6-leave-corrections`); Step 7 (settings, salary, reports, branch transfers) is migration 026. Both are merged.
The final round (expense claims, admin web Premium v2, face match) is migration 027. Engineering rules: see `/CLAUDE.md`.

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

## Step 7: admin modules (as built)
- **Settings (Manager only)**, stored in the database (`app_settings`, every save logged in
  `app_settings_history` + audit):
  - company name / address / contact line and logo (`company_logo`, PNG/JPEG ≤ 1 MB) used by all
    PDFs. Empty values fall back to the old environment values, then the Grazetech defaults.
  - leave numbers (`leave_policies`): CL / SL / EL per year and EL carry-forward max, from a year
    onwards (this year or later; past years keep their numbers). Default 12 / 6 / 12, carry 6.
  - attendance: punch-out minimum minutes (overrides the old `PUNCH_OUT_MIN_SECONDS` once saved),
    default office radius (used when a branch location is saved without a radius), and branch
    transfers on/off. The compose flag `BRANCH_TRANSFERS_ENABLED` is no longer read.
- **Salary (Manager only)**: the existing payroll engine (`payroll*.py`). The screen runs a month,
  sorts rows into Needs attention / Ready / Approved / Paid, approves and marks Paid in bulk (with an
  optional payment reference stored on the period lock), and opens a review page (day by day,
  issues, set daily rate, adjustments, reopen, payslip PDF). `GET /api/v1/payroll?summary=true`
  returns the light rows.
- **Reports & Downloads**: `GET /api/v1/registers/{attendance|leave|late-absent|branch-summary}.xlsx
  ?month=YYYY-MM[&branch_id=]`. HR/Admin always gets their own branch. Plus the existing
  service-report ZIP.
- **Branch Transfers (Manager only, setting must be on)**: `branch_transfers` keeps history
  (append-only; a scheduled transfer can be cancelled). Effective today = applied at once; later
  dates are applied by the delivery worker (`ops/delivery.py`, every minute) and when the list is
  opened. `correction_policy.branch_on` reads the history, so past days, payroll and leave stay with
  the old branch. Employees only (not HR/Admin accounts). Editing the branch on the employee form
  stays blocked.

## Final round (as built)
- **Expense claims** (`/api/v1/expenses`, migration 027): date, category (Travel, Fuel, Food,
  Lodging, Parts, Other), amount, note and a bill (photo or PDF, cleaned by `joining.clean_upload`,
  stored encrypted). Date is up to 60 days back, never future, and not in a Paid month.
  Approvers follow the leave rules (Employee → branch HR/Admin or Manager; HR/Admin → Manager;
  Manager → auto-approved and logged); reject needs a note; the claimant can cancel a pending claim.
  Optional monthly limit per category (Settings → Expense claims) only warns (`over_limit`).
  Approved claims are added to that month's salary as `reimbursements` / `reimbursement_total` in
  the snapshot and a separate payslip line; final = earnings + reimbursement + adjustments. A Paid
  month locks its claims. Notifications + push (`EXPENSE_*`, target `Expenses`).
- **Admin web Premium v2**: shared `GwHero` (navy hero), `GwKpi` / `GwKpiRow`, `GwAvatar`,
  `GwTableCard` and a DataTable theme in `eafs_core`; every desktop module uses the hero header.
- **Face match** (`app/face.py`, review flag only, never blocks a punch):
  - Models: OpenCV Zoo YuNet (MIT) for detection and SFace (Apache 2.0) for recognition, run with
    `opencv-python-headless` (Apache 2.0) on our server. `ops/fetch_models.py` downloads them at image
    build time and checks pinned SHA-256 values; `FACE_MODEL_DIR` (default `/srv/models`).
  - DPDP: the employee gives consent once in Profile (notice: purpose, retention, withdrawal).
    Without consent nothing is processed. Reference photo (taken in the app, or the New Joining
    photo set by HR) and the face signature are stored encrypted and deleted on withdrawal and on
    relieving (`face.erase`, called from `documents.relieve`). Each punch keeps only result + score.
  - The delivery worker checks recent punch-ins every 20 s. Settings → Face check: on/off and
    strictness (Relaxed 0.30, Normal 0.363, Strict 0.45 cosine). Live Attendance shows "Face OK" /
    "Face mismatch — review" / "No face — review"; HR/Admin marks it reviewed (once, with a note).

## After merge (VPS)
`sudo eafs-update self && sudo eafs-update web && sudo eafs-update backend`
(the backend update runs any new migrations, e.g. 027, and rebuilds the image with the face models).
