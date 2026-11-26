# Grazetech Workforce — fresh production deployment preparation

**Prepared only. No VPS connection, containers, production accounts, production secrets or deployment performed.** Every command below is for a later approved VPS session. Do not run it merely because this file exists.

## Architecture / boundaries

Target: Ubuntu24.04, PostgreSQL17, /opt/apps/grazetech-workforce. API: https://workforce.anstaacademy.online. Packagecom.eafs.mobile unchanged. No local employee, attendance, service, payroll, test records or local encryption keys are imported.

Existing Caddy container grazetech-ansta-proxy keeps shared_web, all its current ports/config/volumes and existing ANSTA routes. This stack does not define, recreate, stop or replace Caddy/ANSTA. New external, internal ingress bridge grazetech-workforce-ingress contains only Caddy and this API. API also joins an internal database network. DB, delivery, reminders and tools never join shared_web/ingress. Delivery alone has a separate outbound bridge for eventual SMTP; no service publishes host ports. Backend rejects non-Caddy transport peers except localhost health endpoints.

API trusts only the exact CADDY_INGRESS_IP, never a subnet/wildcard. Caddy overwrites X-Forwarded-For from the socket peer and strips unrelated forwarded headers. Uvicorn proxy rewriting remains disabled, preventing double trust. PUBLIC_API_HOST and HTTPS scheme are verified for trusted production requests. Users behind the same real NAT still share the existing client-IP throttle policy; no business/auth policy has been changed. A future CDN/load-balancer needs a separately reviewed edge-trust configuration, not arbitrary client headers.

Runtime caps: API1536MiB/0.75CPU, DB1024MiB/0.5CPU, delivery512MiB/0.25CPU, reminders192MiB/0.1CPU; approximately3.19GiB and1.6CPU total. Tools512MiB/0.5CPU run only on demand. These are conservative initial caps, not measured throughput guarantees. Check actual ANSTA/Caddy/OS consumption on the7.8GiB/2CPU VPS before accepting the budget. API has one process/concurrency8; DB max_connections60/shared_buffers256MiB. Tune only after workload testing.

## Files and credentials

Use compose.production.yaml, never the local compose.yaml for production. backend/Dockerfile.production is a separate non-root10001 image, read-only runtime filesystem, private umask077, writable tmpfs/private-media, dropped capabilities and bounded logs. No runtime command migrates or seeds data.

Copy deployment/production.env.example to root .env.production only during approved configuration. It contains placeholders only. Fill all values privately; directory0700/files0600. Runtime DSN must use workforce_runtime@db; migration DSN workforce_migrator@db; both must point to the selected fresh POSTGRES_DB. Use percent-encoded URL passwords, matching their secret files exactly; the preflight accepts PostgreSQL URLs, not arbitrary libpq options. Database roles set the workforce,pg_catalog search path; do not override it in a DSN. Use three distinct strong database passwords, never bootstrap-admin credentials in runtime DSNs.

Create restricted secret files postgres_admin_password, migrator_password and runtime_password in SECRETS_DIR. None are supplied/generated here. The DB root entrypoint reads these0600 bind-mounted files before the official postgres UID drop; this avoids depending on unsupported file-secret uid/mode remapping. On first empty PGDATA only,010_roles.sh creates NOLOGIN workforce_owner, migration login with owner membership and restricted runtime login. Runtime gets schema usage, table SELECT/INSERT/UPDATE except migration-history writes, sequence usage/select and function execute. No owner membership, DDL, DELETE, database creation or role administration. Public DB privileges/public schema creation are revoked. No application accounts are created.

Fresh JOINING_DATA_KEY must be URL-safe base64 encoding exactly32 random bytes, generated with an approved secret manager only after approval and escrowed encrypted separately. No local keys/data are reused. Set Manager-confirmed EMPLOYEE_ID_PREFIX, correct IANA timezones and approved Grazetech company details. Existing bundled wordmark paths inside the container are /srv/app/assets/grazetech-workforce-wordmark.png. Current India-oriented policy normally uses Asia/Kolkata; obtain the confirmed organization/branch settings rather than guessing.

SMTP is deliberately forced to the test adapter; no SMTP credentials are passed. Simplified reports do not create legacy mail jobs. The legacy worker still prepares approved PDFs, but test mode terminally records delivery as TEST_STORED: do not expect these jobs to be mailed automatically when SMTP is later approved. Review queue/business policy before real customer traffic and before any separately approved SMTP override. Module9 branch transfers are forced disabled; synthetic dashboard mode is forced off.

## Future approved VPS procedure (not executed)

### A. Inspect and select configuration

```bash
cd /opt/apps/grazetech-workforce
umask 077
docker version
docker compose version
docker stats --no-stream
free -h
df -h
docker network ls
docker network inspect shared_web
docker inspect grazetech-ansta-proxy --format '{{range .Mounts}}{{println .Source "->" .Destination}}{{end}}'
docker inspect grazetech-ansta-proxy --format '{{index .Config.Labels "com.docker.compose.service"}}'
```

Review every existing network/host route and select an UNUSED RFC1918 ingress subnet, separate static Caddy/API addresses, excluding network/gateway/broadcast. No subnet is preselected in production templates. Fill private environment/secret files; do not source the Compose env file as a shell script. Use the actual confirmed company/ID/timezone settings. Do not upload work/, local databases, private media, test schemas, APKs or private local credentials. Back up the existing Caddy configuration separately before a future change.

```bash
python3 deployment/validate_env.py .env.production
docker compose --env-file .env.production -f compose.production.yaml config --quiet
```

Do not run config without --quiet on a private environment; it can print secrets. The Python check prints field names/status only and never contacts a service. Network-overlap checks still require operator review. Check DNS A/AAAA,80/443 firewall/ACME access and server clock synchronization. No database/API host ports should be opened. Confirm installed Caddy supports the prepared request_body directive.

### B. Build and create only the fresh database

```bash
docker compose --env-file .env.production -f compose.production.yaml build api
docker volume inspect grazetech-workforce-pgdata
```

For FIRST deployment the volume-inspect result must show it does not exist. If a volume already exists, STOP and investigate; never run down -v or delete it to force initialization. Review the Linux build, pinned dependency resolution and image identity before continuing.

```bash
docker network create --driver bridge --internal --subnet '<REVIEWED_UNUSED_SUBNET>' grazetech-workforce-ingress
docker compose --env-file .env.production -f compose.production.yaml up -d db
docker compose --env-file .env.production -f compose.production.yaml ps
```

Replace the network placeholder with the reviewed value matching .env.production. Verify fresh DB health, role/schema ownership and that no imported data exists. If init fails, do not blindly restart/delete the volume: initialization scripts run only on empty PGDATA; diagnose and use a separately reviewed recovery step.

### C. Controlled migrations and runtime health

```bash
docker compose --env-file .env.production -f compose.production.yaml --profile tools run --rm migrate
docker compose --env-file .env.production -f compose.production.yaml up -d api reminders delivery
docker compose --env-file .env.production -f compose.production.yaml exec -T api python -m ops.health api
docker compose --env-file .env.production -f compose.production.yaml ps
```

The migrate tool SET ROLEs to workforce_owner, applies the same001–017 transaction runner, then grants restricted runtime access. It refuses populated employee data; this is a fresh-only tool, not an automatic upgrade procedure. Verify001–017, workforce search path, role ownership, zero employee accounts and media write access. Only health/live and health/ready bypass the proxy requirement on container loopback. A healthy API does not imply a Manager exists.

Optional approved write-permission check (creates/removes only its own temporary marker):

```bash
docker compose --env-file .env.production -f compose.production.yaml --profile tools run --rm manager python -c 'import tempfile; f=tempfile.TemporaryFile(dir="/srv/private-media"); f.write(b"check"); f.close(); print("Private-media writable")'
```

### D. Separately approved Caddy attachment/routing

```bash
docker network connect --ip '<CADDY_INGRESS_IP>' grazetech-workforce-ingress grazetech-ansta-proxy
```

Use exactly the private address confirmed in .env.production. This attaches the existing container; it does not recreate it or remove shared_web. Merge only deployment/caddy/workforce.caddy into the EXISTING host-side Caddy config (or its already mounted import directory) after inspecting its mounts. Do not overwrite existing ANSTA site blocks. The example validation commands below assume the verified container path is /etc/caddy/Caddyfile; substitute the actual mounted path if different.

```bash
docker exec grazetech-ansta-proxy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
docker exec grazetech-ansta-proxy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
curl --fail https://workforce.anstaacademy.online/health/live
curl --fail https://workforce.anstaacademy.online/health/ready
```

Do not reload if validation fails. A manual network connection does not survive container recreation: after a separate review of the actual existing Caddy Compose service, persist this additional external network/static address while retaining ALL existing networks, ports, volumes and routes. No speculative Caddy override is supplied because its current service definition was not inspected.

Acceptance must verify forged client forwarded headers cannot alter the actual client seen by login throttling, HTTPS redirects remain HTTPS, untrusted direct API requests are denied and no5432/8000 host ports exist. Verify existing ANSTA routes still work. No CORS wildcard is needed for native Android; browser access would require separate origin review.

### E. First real Manager — separate explicit authorization

Only after successful health/security checks AND authorization for the real identity:

```bash
docker compose --env-file .env.production -f compose.production.yaml --profile tools run --rm manager python -m app.bootstrap --email '<REAL_MANAGER_EMAIL>' --name '<REAL_MANAGER_NAME>'
```

Password is prompted/confirmed privately, never an argument. No real identity/password is supplied here. This creates only the first Manager and refuses an existing active Manager. Configure real branches, employee prefix/rates and explicit payroll policies through authorized workflows later. Never seed or import dummy accounts.

## Backup, recovery and maintenance

See RESTORE.md and backup.sh. Backups are NOT operationally verified. After approval, import/verify an off-server GPG encryption recipient and run, in a scheduled maintenance window:

```bash
bash deployment/backup.sh '<RESTRICTED_BACKUP_DIRECTORY>' '<VERIFIED_GPG_FINGERPRINT>' '<KEY_ESCROW_REFERENCE>'
```

Use the literal reference, never the JOINING_DATA_KEY as the third argument. The script uses flock, coordinates application quiescence, dumps the workforce schema, copies private media from the stopped API container, records migration/checksum manifests, encrypts the bundle and resumes only previously running workforce services. It neither stops Caddy/ANSTA nor installs a schedule. Validate off-server transfer, retention and a complete isolated restore/key-recovery drill before claiming backup readiness. No restore-to-production automation is supplied.

All runtime services have restart policies, bounded JSON logs and health checks. Docker restart policies do not automatically restart unhealthy-but-running containers; configure monitoring/alerts later. Log no bearer tokens, request bodies, full GPS, private documents or credentials. API access logs are disabled to avoid PII in query strings. Existing Caddy logging policy still needs inspection/redaction. Monitor disk/backup growth, upload/PDF failures and legacy outbox uncertainty. Real SMTP and production load/device acceptance require separate approval.

## Android production connection — documentation only

The existing debug APK still targets local development and is preserved. Later set the existing Gradle property to https://workforce.anstaacademy.online while retaining applicationIdcom.eafs.mobile:

```bash
./gradlew :app:assembleRelease -PeafsApiUrl=https://workforce.anstaacademy.online
```

Do not run this as a production release step yet. Release signing is not currently configured; this alone will not produce an approved production-signed artifact. Choose/secure the release key, signing configuration, update/distribution strategy and device acceptance separately. Current debug/release certificate differences affect upgrades; do not uninstall or overwrite devices as a workaround without approval. No Android code/build/APK was modified by this deployment preparation.

## Validation status

See validation/ for executed local tests and syntax/policy results. Local Docker/Caddy executables are unavailable, so actual `docker compose config --quiet`, image build, entrypoint/volume behavior, installed Caddy parsing and end-to-end TLS/networking remain pending approved runtime validation. Windows-local PostgreSQL tests use a completely separate test cluster, not the original application data directory or any VPS. No production secrets, networks, containers, records, accounts, timers or deployment were created.

Reference specifications: https://caddyserver.com/docs/caddyfile/directives/reverse_proxy and https://docs.docker.com/reference/compose-file/services/ .
