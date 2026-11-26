#!/bin/sh
set -eu
# Root reads0600 file-backed Compose secrets before the official UID drop.
[ "$(id -u)" = 0 ] || { echo 'Database secret loader requires the official initial root entrypoint' >&2;exit 1; }
export POSTGRES_PASSWORD="$(cat /run/secrets/postgres_admin_password)"
unset POSTGRES_PASSWORD_FILE
[ -n "$POSTGRES_PASSWORD" ]
if [ ! -s "${PGDATA:-/var/lib/postgresql/data}/PG_VERSION" ];then
    export GW_MIGRATOR_PASSWORD="$(cat /run/secrets/migrator_password)"
    export GW_RUNTIME_PASSWORD="$(cat /run/secrets/runtime_password)"
fi
exec /usr/local/bin/docker-entrypoint.sh "$@"
