# Implemented Attendance API

All routes are `/api/v1/attendance`, with existing Bearer authentication. Mutations require a currently active EMPLOYEE, apply only to that employee and recheck the session after obtaining an employee lock. ADMIN monitors/reads; no on-behalf attendance writes. Owner/admin reads are reauthorized; non-owned records return 404. No private storage path is returned.

| Method / path | Input | Result |
|---|---|---|
| GET /me/current | Employee session | state and open attendance or null |
| POST /selfies | Idempotency-Key UUID, Content-Type image/jpeg or image/png, raw image bytes (not multipart), at most 10 MiB | 201 upload_id/expires_at; private normalized JPEG, EXIF removed, input at most 20 million pixels, output bounded to 1600x1600 |
| POST /punch-in | Key; selfie_upload_id and location | 201 record/state/server Punch In time |
| POST /{id}/duty-report | Key; report fields below | 201 report_id/server submitted_at/state |
| POST /{id}/punch-out | Key; location | 200 closed record/server Punch Out time; 409 without report |
| POST /operations/resolve | operation (PUNCH_IN/DUTY_REPORT/PUNCH_OUT), original key/body and attendance_id when applicable | committed/result; or records cancellation and returns committed=false, blocking any delayed original command |
| GET /me/history | Employee; limit default 50/max 100, offset | Own records in stable descending Punch In/id order |
| GET /admin/records | Admin; q employee-name literal search, employee_id, state OPEN/CLOSED/REPORT_PENDING, since/until with timezone offsets, limit/offset | Authorized monitoring; interval is Punch In within [since,until) |
| GET /{id} | Owner/admin | Record/state/location metadata |
| GET /{id}/duty-report | Owner/admin | Immutable report snapshot |
| GET /{id}/events | Owner/admin | Ordered immutable event history |
| GET /{id}/selfie | Owner/admin | Authenticated image stream, no-store |

Location object: latitude [-90,90], longitude [-180,180], finite nonnegative accuracy_m (max 20,000,000), integer age_ms [0,30000], precision PRECISE/APPROXIMATE. No caller-supplied employee ID, event timestamp, state or file path. A legitimate exact replay is checked before current state, so it cannot create another event. New keys for duplicate punch/report transitions return 409. Event timestamps come from one PostgreSQL clock_timestamp() after lock/validation; client location metadata remains untrusted diagnostic data, not server proof of GPS freshness or anti-spoofing.

Report: hospital_branch (1-200 nonblank), assigned_work (1-4000 nonblank), activity_counts containing exactly scanning, record_shifting, refilling, merging, supporting_work, quality_check, bookmark; other_counts optional, at most 20 distinct trimmed labels of 1-80 characters; ip_files/ip_pages/op_files/op_pages; remarks up to 4000. Counts are strict whole integers 0..2147483647. Server snapshots employee_name; form version is pdf-v1-provisional. No Google Form parity claim.

States: NOT_PUNCHED_IN -> OPEN_REPORT_REQUIRED -> OPEN_REPORT_SUBMITTED -> CLOSED. Current endpoint returns NOT_PUNCHED_IN after closure; closed rows stay in history. One report per session, one open session, no midnight reset. Administrator deactivation blocks further API access; reactivation is the supported operational recovery for a legitimately still-open session.

Error detail is `{code,message}` for attendance business errors; existing identity errors still use string detail and framework validation uses its normal 422 format. Android handles all forms. 401 missing/expired/revoked session; 403 role; 404 unavailable/non-owned; 409 transition/key conflict/cancelled operation; 413 image limit; 415 invalid/type-mismatched image; 422 input/missing or expired selfie; 503 storage/DB availability. Requests never accept filenames, paths, spoofed names or timestamps.

Success command receipts are immutable. Resolve may instead store a status-409 cancellation tombstone, under the same employee lock, so an original delayed request cannot commit afterward. Android saves an encrypted original operation before sending; resolution uses the same normalized request and target identity. It never automatically replays an old location on restart. New capture/submission uses a new key only after resolution. Report data can be recovered into the form for a new user-confirmed attempt.

No general attendance/report edit, delete, admin closure, continuous tracking, export or payroll endpoint is implemented. No other service-task endpoint was added in this phase.
