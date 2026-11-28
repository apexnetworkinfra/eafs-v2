# Grazetech Workforce: engineering rules

Attendance / HR / field-service system for Grazetech staff in India.
FastAPI + PostgreSQL backend (Docker on a VPS), Flutter employee app and admin app (web + Android),
shared Flutter package `packages/eafs_core`. GitHub Actions publish releases from `main`; the VPS
updater pulls them.

## Workflow
- Work on a feature branch. Never push to or merge into `main`; the owner merges ("merge it").
- The owner approves designs. Before coding a screen that is not in the approved Premium v2 design,
  show a short mockup / plan and get approval. Backend work can go ahead meanwhile.
- Ask the owner's open questions once, up front, then keep building with safe defaults.
- Read only the files you need, build in one pass, push once CI-ready. Done = both CI workflows
  (`backend`, `apps`) green and a PR with a plain-English summary and the VPS commands:
  `sudo eafs-update self && sudo eafs-update web && sudo eafs-update backend`.

## Hard rules
- Never change `compose.production.yaml`.
- No secrets in the repo, logs or chat. Never ask anyone for passwords, tokens or keys.
- Never write into immutable attendance tables; show derived state (leave, corrections) at read time.

## Backend
- Migrations: `backend/migrations/NNN_name.sql`, additive only, never edit old ones. Wrap in
  `BEGIN; SET LOCAL lock_timeout='5s'; … INSERT INTO schema_migrations(version) VALUES(N); COMMIT;`.
  No GRANT lines.
- When adding migration N, bump every version pin (CI fails otherwise): `backend/app/main.py`
  (`WHERE version = N`), `deployment/validate_production.py` (`glob("*.sql")))==N`),
  `backend/tests/test_attendance.py`, `test_reports.py`, `test_dashboard.py`,
  `test_archived_accounts.py`, `test_direct_reports.py` (`fetchone()[0],N)`), `test_module1.py`
  (`9 if multiple else N`), `test_identity.py` (2 places) and `test_tasks.py` (list ending `(N,)]`),
  `test_deployment.py` (`range(1,N+1)`). Grep for the old number to be sure.
- Style: psycopg 3 with `dict_row`; `with database() as conn:`; `live(conn, actor)` for employee
  writes; `require_live_admin` + `lock_identity` for admin writes; `employee_scope` / branch checks
  for HR/Admin (LOCATION_ADMIN sees only their branch, MANAGER sees all); Pydantic models with
  `extra='forbid'`; `audit_events.entity_id` is always a real id.
- Idempotent creates take an `Idempotency-Key` header and return the same response on replay.
- Business dates use Asia/Kolkata (`correction_policy.organization_today`).
- Notifications: `SELECT notify_user(...)`; add the message in `notifications.public()` and the
  title in `push.TITLES`; widen `notifications_target_check` when adding a target.
- Tests use a real PostgreSQL (`EAFS_TEST_DATABASE_URL`) and the fixtures in
  `tests/test_attendance.py` (`AttendanceTests`). Some files use CRLF line endings: keep them.

## Flutter
- Shared UI lives in `packages/eafs_core`. Colours only from Premium v2 tokens (`context.gw`,
  `EafsColors`, `GwTone`); spacing from `EafsSpace` / `EafsRadius`; no hard-coded colours.
- Status pills via `GwPill` tones: Approved success, Pending warning, Rejected danger, Leave info.
- Touch targets ≥ 44px (`kEafsMinTouch`), tooltips on icon buttons, readable in light and dark.
- `flutter analyze` must have no errors; plugin versions must build against Android SDK 36.
- If the admin phone tabs change, update `apps/admin/test/widget_test.dart`.
