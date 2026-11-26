# Architecture and database design

Current Phase 3 implementation and executed results: [PHASE3.md](PHASE3.md) and [ATTENDANCE-API.md](ATTENDANCE-API.md). Attendance now uses private normalized selfies, immutable event/receipt records, per-employee transactions and DB-generated timestamps. Interrupted requests resolve through committed/cancelled receipts rather than automatically resending old locations. Native CameraX/foreground location/form/history/monitoring code compiled; device execution remains unverified. PDF/email/Tasks components below remain future architecture, not completed services.

## Decision
Kotlin + Jetpack Compose for native Android; FastAPI for a versioned HTTPS JSON API; PostgreSQL for centralized records; Docker Compose for local services. Private media storage and a separate worker will generate PDFs and deliver email after approval. No web administration portal.

Android -> HTTPS API -> PostgreSQL / private media
Worker -> approved delivery job -> PDF -> email provider

Compose uses the Kotlin Compose compiler plugin; see https://developer.android.com/develop/ui/compose/setup-compose-dependencies-and-compiler . Container setup follows https://fastapi.tiangolo.com/deployment/docker/ . Dependency pins are reproducibility inputs, not claims of newest versions.

## Source layout
- android/app: Compose entry point, dashboard and module navigation.
- backend/app: FastAPI health endpoints; later auth, attendance, tasks, media and approvals routers.
- backend/migrations: ordered PostgreSQL SQL migrations.
- backend/tests: integration tests to be added alongside workflow implementation.
- docs: design, roadmap, requirements, validation and operations.
- compose.yaml: API and private PostgreSQL service.

## Data relationships
Employees have exactly ADMIN or EMPLOYEE roles. Assignments independently carry LEAD or SUPPORT responsibility and acceptance timestamps. Attendance belongs to an employee; its duty report belongs to that attendance session. Calls retain original assigner identity and a generated service number. Assignment rows retain reassignment history. Work updates attach to assignments. Reports are immutable versions; reviews are immutable decisions by the original admin assigner. Media belongs to an update or report. A unique delivery job belongs to an approved review. Audit events are append-only.

Migration 001 implements tables, foreign keys, role/status checks, one open attendance session, one active lead, one active assignment per engineer/call, duty-report Punch Out gate, immutable report/work/review/audit records, and original-assigner review enforcement. Migration SQL has not yet been executed against PostgreSQL.

## Service invariants for later phases
Lock the call row when accepting transitions, changing assignments, submitting reports or reviewing. Validate current active assignment, own acceptance, lead responsibility, report completeness and required photo ownership. Review approval, call closure and one outbox job must commit atomically. Rejection creates no customer email and requires a new immutable report. Protect media through authenticated access checks; never expose storage paths. Use server timestamps and event-only location capture.

Preserve history when employees become inactive; do not delete referenced records. Terminate assignments and append replacements. Audit management actions without storing passwords/tokens or unnecessary location in logs.

## Security implementation plan
Password hashing with Argon2id, short-lived access tokens, rotating/revocable refresh sessions, server-side object authorization, rate-limited login and explicit admin bootstrap. No built-in credentials or public registration. Android tokens stored using Android Keystore-backed protection. Validate upload size, MIME and decoded image format, random private object keys, and ownership. Limit request sizes at proxy and API. API runtime database role should have least privilege, distinct from migration owner.

## Email reliability
Unique approval-job identity prevents duplicate enqueue. Worker claims with PostgreSQL row locking, persists PDF and attempts, and uses a provider idempotency key equal to job ID. An ambiguous provider timeout becomes UNCERTAIN pending reconciliation; blind SMTP retries cannot guarantee no duplicates. Delivery status distinguishes provider acceptance from actual delivery/bounce events. Provider selection and webhook verification remain implementation work.

## Open input
The original Daily Duty Google Form schema remains unavailable. Implement only the named fields provisionally and obtain its exact labels/types/validation before declaring form parity. The database JSON activity map must receive an explicit validated API schema, not arbitrary user-supplied keys.


## Phase 2 implementation update
Identity APIs are now implemented with psycopg transactions, Argon2id passwords, random opaque bearer sessions stored only as hashes, eight-hour absolute expiration and explicit revocation. A fixed-lifetime session replaces the earlier proposed rotating-refresh design for this phase; no JWT signing secret or refresh endpoint is needed. Android AES-GCM/Keystore storage and authenticated requests are implemented but await device validation. First-admin bootstrap is a local interactive command; no public registration exists. Employees are activated/deactivated, never deleted. Password/role/status security changes revoke sessions; current roles are checked server-side. Admin updates serialize under an advisory lock and preserve the last active admin.

Migration 002 adds auth_sessions and persistent login throttles without changing migration 001. The migration runner applies pending scripts transactionally under an advisory lock and preserves version history. Fresh initialization and upgrade of a populated version-1 schema passed real PostgreSQL 17.10 tests. See IDENTITY-API.md and VALIDATION.md for current evidence and limitations.
