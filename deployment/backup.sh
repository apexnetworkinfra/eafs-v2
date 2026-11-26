#!/usr/bin/env bash
# FUTURE APPROVED PRODUCTION USE ONLY. Never run during preparation.
set -euo pipefail
umask 077
cd /opt/apps/grazetech-workforce
backup_root=${1:?Usage: backup.sh ABSOLUTE_BACKUP_DIRECTORY VERIFIED_GPG_FINGERPRINT KEY_ESCROW_REFERENCE}
recipient=${2:?Verified encryption recipient fingerprint required}
key_reference=${3:?Key escrow reference required - NOT the encryption key itself}
case "$backup_root" in /*) ;; *) echo 'Absolute backup directory required' >&2;exit 1;; esac
command -v gpg >/dev/null;command -v flock >/dev/null
gpg --batch --list-keys "$recipient" >/dev/null 2>&1
install -d -m 0700 "$backup_root"
exec 9>"$backup_root/.workforce-backup.lock"
flock -n 9 || { echo 'Another backup is running';exit 1; }
compose() { docker compose --env-file .env.production -f compose.production.yaml "$@"; }
api_id=$(compose ps -a -q api)
[ -n "$api_id" ] || { echo 'Create the application containers before this backup procedure; nothing started' >&2;exit 1; }
running=$(compose ps --status running --services | grep -E '^(api|delivery|reminders)$' || true)
stage=$(mktemp -d "$backup_root/.workforce-stage.XXXXXX")
cleanup() {
    status=$?
    trap - EXIT
    # Only resume exactly the application services that were running before backup.
    if [ -n "$running" ];then compose start $running >/dev/null || status=1;fi
    case "$stage" in "$backup_root"/.workforce-stage.*) rm -rf -- "$stage";; esac
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if [ -n "$running" ];then compose stop $running >/dev/null;fi
compose exec -T db sh -c 'exec pg_dump --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --format=custom --schema=workforce --no-owner --no-privileges' >"$stage/database.dump"
mkdir -m 0700 "$stage/private-media"
docker cp "$api_id:/srv/private-media/." "$stage/private-media/"
compose exec -T db sh -c 'exec psql --no-psqlrc --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -Atc "SELECT version FROM workforce.schema_migrations ORDER BY version"' >"$stage/migrations.txt"
printf '%s\n' "$key_reference" >"$stage/key-escrow-reference.txt"
(cd "$stage";find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum >SHA256SUMS)
stamp=$(date -u +%Y%m%dT%H%M%SZ)
# No private decryption key belongs on the VPS. GPG trust must be established beforehand.
tar -C "$stage" -cf - . | gpg --batch --encrypt --recipient "$recipient" --output "$backup_root/workforce-$stamp.tar.gpg.part"
mv "$backup_root/workforce-$stamp.tar.gpg.part" "$backup_root/workforce-$stamp.tar.gpg"
sha256sum "$backup_root/workforce-$stamp.tar.gpg" >"$backup_root/workforce-$stamp.tar.gpg.sha256"
printf '%s\n' 'Encrypted local backup prepared. Off-server upload and isolated restore verification are still required.'
