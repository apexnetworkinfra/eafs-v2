#!/bin/sh
set -eu
# Official postgres entrypoint runs this only for an empty, fresh PGDATA.
: "${GW_MIGRATOR_PASSWORD:?Root loader must provide the migrator secret}"
: "${GW_RUNTIME_PASSWORD:?Root loader must provide the runtime secret}"
[ -n "$GW_MIGRATOR_PASSWORD" ] && [ -n "$GW_RUNTIME_PASSWORD" ]
psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\set ECHO none
SET log_statement = 'none';
SET log_min_error_statement = 'panic';
\getenv production_db POSTGRES_DB
\getenv migrator_password GW_MIGRATOR_PASSWORD
\getenv runtime_password GW_RUNTIME_PASSWORD
BEGIN;
REVOKE ALL ON DATABASE :"production_db" FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE ROLE workforce_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE workforce_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'migrator_password';
CREATE ROLE workforce_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'runtime_password';
GRANT workforce_owner TO workforce_migrator;
GRANT CONNECT ON DATABASE :"production_db" TO workforce_owner,workforce_migrator,workforce_runtime;
CREATE SCHEMA workforce AUTHORIZATION workforce_owner;
REVOKE ALL ON SCHEMA workforce FROM PUBLIC;
ALTER ROLE workforce_migrator IN DATABASE :"production_db" SET search_path TO workforce,pg_catalog;
ALTER ROLE workforce_runtime IN DATABASE :"production_db" SET search_path TO workforce,pg_catalog;
COMMIT;
SQL
unset GW_MIGRATOR_PASSWORD GW_RUNTIME_PASSWORD
