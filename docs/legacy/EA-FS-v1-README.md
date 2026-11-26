# EA & FS — Online Android Application

One native Kotlin/Jetpack Compose Android app with **Manager**, **Location HR/Admin** and **Employee** permissions. Two primary modules: **Attendance** and **Tasks / Service Reports**. FastAPI + PostgreSQL are required; the historical offline target is not the final product.

## Implemented workflows

- Employee login, selfie/GPS Punch In, server timestamps, one open attendance session, direct GPS Punch Out without any report prerequisite (historical duty reports preserved), own attendance history.
- Employees submit direct service reports without task assignment, acceptance or approval: authenticated employee identity, server service date/timestamp, customer/site, address and work description. Own reports only; duplicate retries are protected.
- Admin dashboard retains navy/teal styling, employee/presence/absence metrics and attendance history. Employee account creation/edit/deactivation retained.
- Admin views all direct reports, groups by employee, searches employee/site and filters service dates. Employee directory → employee reports → load/preview/save that employee's separate PDF.
- Historical task collaboration, reassignment, original-assigner approval and approved service PDFs remain available under **Legacy tasks & charts**. Direct reports never create task approvals or customer email jobs.

[Current Module 1 implementation, migration precautions and validation](docs/MODULE1.md) · [Earlier online implementation](docs/FINAL-ONLINE.md) · [Public GitHub checklist](docs/PUBLICATION-CHECKLIST.md)

## Local backend

1. Install Docker with Compose. Copy `.env.example` to `.env` and replace the placeholder PostgreSQL password. Never commit `.env`.
2. Run `docker compose up --build -d db api`. This starts PostgreSQL and FastAPI, applies migrations **001–008** and retains existing volumes. Do not remove volumes to fix an upgrade.
3. Check `http://127.0.0.1:8000/health/ready`.
4. Create the first Manager with `docker compose exec api python -m app.bootstrap --email admin@example.com --name "Your Admin Name"`. The password is prompted; no default credentials exist.
5. Create employee accounts through Attendance → Employees. Manager manages branches and HR accounts. New employees require an active branch; HR manages only its own branch. Management and uncoded legacy employees use email/password; employees with permanent IDs use ID/password. No IDs are issued in Module 1.

The worker is unnecessary for direct reports and their on-demand employee PDFs. Start the legacy worker only when explicitly operating legacy approved-report delivery; keep EMAIL_ADAPTER=test unless controlled SMTP has been authorized. The default configuration sends no real email.

## Android

Use the existing JDK 17/Android SDK and Gradle wrapper. From `android/`:

```powershell
.\gradlew.bat --no-daemon '-Pkotlin.compiler.execution.strategy=in-process' '-PeafsApiUrl=http://127.0.0.1:8000' :app:assembleDebug
```

For a USB phone, reverse device port 8000 to the local backend port. Debug HTTP is limited to loopback/emulator addresses. Build production with an approved trusted HTTPS endpoint and privately managed release signing; an example HTTPS domain is deliberately nonfunctional. The final candidate is version **0.9.0-module1/code 11**, package **com.eafs.mobile**, and is delivered separately from validated APKs. Debug APKs/build outputs are excluded from public source.

Historical `:offline` remains a separate source/build target and application ID. It is preserved but is not part of this online implementation or candidate APK.

## Validation and release limits

See FINAL-ONLINE.md for exact executed tests and device limitations. This is a first working candidate, not production acceptance. VPS HTTPS, release signing, backups/restores, least-privilege roles, storage ownership, monitoring, load/device acceptance and retention decisions remain required. No cloud deployment or GitHub publication is performed automatically.

## Publication hygiene

The ignore file excludes secrets, keys, databases, media, generated PDFs/APKs, local validation evidence and host-specific helpers. Only curated public documentation is included by default. There is currently no local Git repository/history to audit; review staged source and any imported history before public publication. No uploads or pushes have been performed.
