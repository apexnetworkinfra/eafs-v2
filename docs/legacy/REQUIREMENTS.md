> Historical foundation-era status table below. Later implementation supersedes its pending Tasks/PDF entries. Current traceability: PHASE3.md (pages 5–7), PHASE4.md (8–12), PHASE5.md (13), PREMIUM-ADMIN-DASHBOARD.md and CLIENT-DEMO.md. Page 14 production acceptance and exact original Form parity remain pending.

# PDF requirements baseline

Source: existing `outputs/EA-FS-reference-review.md`, reviewed before creation. All 14 pages remain the acceptance baseline. The old document describes an inspection that is now superseded by the user's new-project instruction.

| Page | Requirement | Current evidence/status |
|---|---|---|
| 1 | One Android app, two modules, two roles | Android skeleton; role DB checks; not end-to-end tested |
| 2 | Attendance/Tasks, VPS records, no web portal | Two tiles, Compose API/DB foundation; no connected data |
| 3 | Admin/employee permissions; lead/support responsibilities | Identity backend and two-role authorization tested on PostgreSQL; Android screens implemented, device validation open |
| 4 | Two dashboard tiles and authorized navigation | Dashboard retained behind login; admin management within Attendance; Gradle APK build passed; device validation open |
| 5 | Selfie/GPS Punch In; duty report gate; GPS Punch Out; history | Backend/events/secure selfie/mandatory report/own history implemented and PostgreSQL tested; native CameraX and event-only location built; physical capture pending |
| 6 | Native duty form matches Google Form | All PDF-named fields plus labelled other counts implemented; server validation/identity snapshot tested; original Google Form parity and device form acceptance pending |
| 7 | Management inside Attendance and Tasks | Employee and attendance/report admin monitoring inside Attendance implemented; APIs tested and APK built; device acceptance and Tasks management pending |
| 8 | Call creation, unique ID and lead/support/photo assignment | Initial schema; API/UI pending |
| 9 | Independent acceptance, shared updates, lead final submission | Assignment schema; workflow pending |
| 10 | Reports/photos inside task | Schema; workflow and UI pending |
| 11 | Completion review; mandatory On Hold reason; open call | Schema fields/checks; transition rules pending |
| 12 | Reassignment retains ID and history | Append-only work/report tables; reassignment pending |
| 13 | Original assigner approval; locked PDF/email; rejection/new report | DB review constraint and immutable reports; execution untested; PDF/email pending |
| 14 | Secure central architecture/storage/delivery | PostgreSQL identity/API/session persistence tested; Keystore storage implemented but untested on device; media/delivery/TLS deployment pending |
