# Grazetech Workforce (EA&FS v2) — Attendance, HR & Service Management

One backend and two Flutter apps that share one core, hosted on the existing Grazetech VPS.

| Folder | What it is | Runs on |
| --- | --- | --- |
| `backend/` | FastAPI + PostgreSQL 17 API (carried over from EA-FS v1, migrations 001–017) | Hostinger VPS, Docker |
| `deployment/` | Production Compose, Caddy, PostgreSQL roles, encrypted backup and restore | Hostinger VPS |
| `apps/employee/` | Employee app: punch with selfie + GPS, attendance, service reports, payslips | Android, iPhone |
| `apps/admin/` | Manager and HR/Admin app: all modules, role-based menus | Web, Windows, Android |
| `packages/eafs_core/` | Shared design tokens, theme, API client and models | Used by both apps |
| `docs/` | v2 spec, legacy v1 docs | — |

- Spec: [EA&FS v2 — Architecture & Build Spec](https://claude.ai/artifact/1CA2xFdvWJnJdv8yz8Kvnw) (summary in `docs/SPEC-v2.md`)
- Screen designs: [EA&FS Attendance App — Screen Designs](https://claude.ai/artifact/9HNLUXvK4HQexQUEiwwCbR)

## Status

| Part | State |
| --- | --- |
| Backend v1 (attendance, joining, shifts, corrections, service reports, salary, notifications) | Copied from EA-FS, running in production at `workforce.anstaacademy.online` |
| Backend v2 (documents, journey, relieving, automatic PDFs, `/api/v2`) | Not started — Phase 1 |
| `eafs_core` (tokens, theme) | Started |
| Employee app | Skeleton — Phase 2 |
| Admin app | Skeleton — Phase 3 |

## Hosting (confirmed 26 Nov 2026)

Everything runs on the existing Grazetech Hostinger VPS (`srv1903295`, 187.52.117.102), behind the existing Caddy container `grazetech-ansta-proxy`. No new server.

| Address | Serves | State |
| --- | --- | --- |
| `api-attendance.grazetech.in` | Backend API (`PUBLIC_API_HOST`) for the phone and Windows apps | Live: v2.0.0, schema 018 (26 Nov 2026) |
| `attendance.grazetech.in` | Admin web app; `/api/*` forwarded to the API by Caddy | Live: admin web v0.1 served by `grazetech-attendance-admin` (nginx, network `shared_web`) from `/opt/apps/grazetech-workforce/admin-web` |
| `workforce.anstaacademy.online` | Old v1 address | Retired: backend now rejects this host (400) |

Production data lives in Docker volumes `grazetech-workforce-pgdata` and `grazetech-workforce-private-media` (Compose project `grazetech-workforce`, `/opt/apps/grazetech-workforce/grazetech-workforce-vps-package`). Never delete these.

## Ground rules

- Never reset or drop the production database. New database work = new migrations from `018`.
- Keep `/api/v1` working for the current Android build until v2 apps replace it.
- No secrets in git: `.env.production`, `deployment/secrets/*`, signing keys and Firebase files stay out (see `.gitignore`).
- Every new endpoint checks role and branch on the server and has tests.

## Backend — local run

```bash
cp .env.example .env            # set a local PostgreSQL password
docker compose up --build -d db api
curl http://127.0.0.1:8000/health/ready
docker compose exec api python -m app.bootstrap --email you@example.com --name "Your Name"
```

Tests (from `backend/`, with a disposable PostgreSQL):

```bash
pip install -r requirements.txt -r requirements-dev.txt
EAFS_TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/eafs_test python -m unittest discover -s tests -v
```

## Apps — local run

Needs Flutter 3.24+.

```bash
cd apps/employee && flutter create --platforms=android,ios . && flutter pub get && flutter run
cd apps/admin    && flutter create --platforms=web,windows,android . && flutter pub get && flutter run -d chrome
```

`flutter create .` only adds the platform folders; it keeps the `lib/` and `pubspec.yaml` already here.

## Production deployment

See `deployment/README.md` and `deployment/RESTORE.md`. Back up before every migration.

### Server notes (26 Nov 2026)

- Caddyfile on the host: `/opt/apps/proxy/Caddyfile` (bind-mounted into `grazetech-ansta-proxy` as `/etc/caddy/Caddyfile`). Back up before editing; always `caddy validate` before `caddy reload`.
- Old Next.js attendance portal (`/opt/apps/grazetech-attendance-portal`) archived to `/opt/backups/grazetech-attendance-portal-src-20261126.tgz`; its test container `grazetech-eafs-private-test` is stopped. Remove the folder after v2 admin web is live.
- 26 Nov 2026: 21 unused Grazetech website containers stopped (restart policy set to `no`; `docker start <name>` restores one). RAM in use fell from 3.6 GB to 1.6 GB (6.2 GB available).
- Live website `grazetech.in` is served by `grazetech-v3-service-content-test` (despite the name). Also live: `grazetech-hr-downloads`, `grazetech-premium-showroom`. Do not stop these.

### v2 deployment (26 Nov 2026)

- Backend: bundle from the `backend-latest` release unpacked to `/opt/apps/grazetech-workforce/releases/v2-20261126`, code copied into the package, image `grazetech-workforce-backend:2.0.0`, `python -m ops.upgrade --i-have-a-verified-backup` (017 -> 018). Rollback copies: `backend.v1-before-v2`, `.env.production.before-v2`, image `1.0.0`.
- Admin web: `grazetech-workforce-admin-web.zip` from the `apps-latest` release unpacked into `/opt/apps/grazetech-workforce/admin-web` (bind-mounted read-only into nginx). To update: unpack the new zip into the same folder.
- Backups before the upgrade: `/opt/backups/workforce/workforce-20261126T150805Z.tar.gpg`.
