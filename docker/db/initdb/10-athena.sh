#!/usr/bin/env bash
# Bootstrap Athena's role and database. Runs once, on an empty data volume,
# via the official image's /docker-entrypoint-initdb.d hook.
set -Eeuo pipefail

: "${ATHENA_APP_DB_PASSWORD:?ATHENA_APP_DB_PASSWORD must be set}"
if [ "${#ATHENA_APP_DB_PASSWORD}" -lt 16 ]; then
  echo "ATHENA_APP_DB_PASSWORD must be at least 16 characters" >&2
  exit 1
fi

# Optional read-only role for encrypted backups (athena-backup.sh).
backup_password="${ATHENA_BACKUP_DB_PASSWORD:-}"
if [ -n "$backup_password" ] && [ "${#backup_password}" -lt 16 ]; then
  echo "ATHENA_BACKUP_DB_PASSWORD must be at least 16 characters" >&2
  exit 1
fi

# Only CI/local test databases need CREATEDB (pytest creates test_athena_db).
# Django's test runner also connects to the "postgres" maintenance database.
createdb_flag="NOCREATEDB"
maintenance_grant="REVOKE CONNECT ON DATABASE postgres FROM athena_app"
case "${ATHENA_APP_DB_ALLOW_CREATEDB:-false}" in
  true)
    createdb_flag="CREATEDB"
    maintenance_grant="GRANT CONNECT ON DATABASE postgres TO athena_app"
    echo "athena: WARNING test mode, athena_app may create databases" >&2
    ;;
  false) ;;
  *) echo "ATHENA_APP_DB_ALLOW_CREATEDB must be true or false" >&2; exit 1 ;;
esac

psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$POSTGRES_USER" --dbname postgres \
  --set=app_password="$ATHENA_APP_DB_PASSWORD" --set=createdb_flag="$createdb_flag" \
  --set=maintenance_grant="$maintenance_grant" <<'SQL'
-- Search/indexing extensions: in template1 so every new database (including
-- pytest's test database) has them; then in athena_db itself.
\connect template1
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS btree_gin;
CREATE EXTENSION IF NOT EXISTS citext;

\connect postgres
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
SELECT format(
  'CREATE ROLE athena_app LOGIN PASSWORD %L NOSUPERUSER %s NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 180',
  :'app_password', :'createdb_flag')
\gexec
CREATE DATABASE athena_db OWNER athena_app TEMPLATE template1;
REVOKE ALL ON DATABASE athena_db FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE athena_db TO athena_app;
REVOKE ALL ON DATABASE postgres FROM PUBLIC;
:maintenance_grant;

\connect athena_db
-- In PostgreSQL 15+ the public schema belongs to the database owner and
-- PUBLIC has no CREATE on it; make that explicit.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO athena_app;
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
SQL

echo "athena: role athena_app and database athena_db created"

if [ -n "$backup_password" ]; then
  psql -v ON_ERROR_STOP=1 --no-psqlrc --username "$POSTGRES_USER" --dbname postgres \
    --set=backup_password="$backup_password" <<'SQL'
-- Read-only: can dump every table, cannot change anything.
SELECT format(
  'CREATE ROLE athena_backup LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 2',
  :'backup_password')
\gexec
GRANT pg_read_all_data TO athena_backup;
GRANT CONNECT ON DATABASE athena_db TO athena_backup;
ALTER ROLE athena_backup SET default_transaction_read_only = on;
SQL
  echo "athena: read-only role athena_backup created"
fi
