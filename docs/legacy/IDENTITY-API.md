# Identity API contract

All paths use `/api/v1`. Bearer tokens are 256-bit random opaque secrets; only SHA-256 token hashes are stored in PostgreSQL. Fixed absolute lifetime: 8 hours, no sliding extension or refresh endpoint in this phase. Sign in again after expiry. Passwords use Argon2id (64 MiB memory, time cost 3, parallelism 2). Password whitespace is preserved.

| Method / path | Authorization | Behavior |
|---|---|---|
| POST /auth/login | Public, throttled | JSON email/password; returns access_token, token_type, expires_at and employee |
| GET /auth/me | Active unexpired session | Own id/name/email/role/active; never password hashes |
| POST /auth/logout | Active session | Revokes this session, returns 204 |
| GET /employees?q=&limit=50&offset=0 | Admin | Literal case-insensitive name/email substring search, paginated; limit at most 100 |
| GET /employees/{uuid} | Admin or same employee | Employee detail |
| POST /employees | Admin | name/email/role/active (default true)/password; 201 or duplicate-email 409 |
| PUT /employees/{uuid} | Admin | Full name/email/role/active plus optional replacement password; preserves record identity/history |

Exactly two stored roles: ADMIN = HR & Task Admin; EMPLOYEE = Attendance & Task Employee. LEAD/SUPPORT remain assignment responsibilities. Backend checks roles/status using the current employee row on each request. Admin writes recheck a live admin session inside a serialized transaction. No public registration or delete endpoint exists. The last active admin cannot be disabled or demoted, including simultaneous attempts.

Deactivation, role changes and password changes revoke all sessions for that employee. Reactivation requires a fresh login; revoked tokens remain invalid. Logout requires server confirmation; the Android app reports network failure and lets the user retry instead of falsely reporting successful server revocation. On expiry or 401, the app clears local session state. Tokens are persisted only as AES-256-GCM ciphertext, protected by a non-exportable Android Keystore key, bound to the configured API address. Android backups are disabled. Keystore behavior and restart/expiry UI require device testing.

Authentication and management actions append audit records. API responses use no-store caching. Login rejects ten failed attempts per normalized-account hash or direct-client hash within a 15-minute window, returning 429 after the limit. Throttles persist in PostgreSQL. Account not found/inactive/invalid password use the same 401 message. Reverse-proxy forwarded addresses are disabled in the local runtime; configure a precise trusted proxy policy before changing this. Large shared-NAT/proxy deployments need rate-limit capacity review.

HTTP status: 401 invalid/expired/revoked session, 403 wrong role/record ownership, 404 unknown employee, 409 duplicate email or last-admin guard, 422 invalid fields, 429 login throttle, 503 database connection unavailable. Network and server errors are shown in Android with retry controls; no hardcoded employee/demo data.
