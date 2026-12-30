#!/usr/bin/env bash
#
# Prove that the application role really is constrained.
#
#   POSTGRES_DB=... POSTGRES_USER=... POSTGRES_APP_USER=... PGPASSWORD=... \
#     ./scripts/verify-audit-grants.sh
#
# Runs inside the `provision-roles` container (postgres:16-alpine), so it needs
# only psql and the same PGHOST/PGPORT the provisioning step uses.
#
# This is the check `provision-db-roles.sh` refers to. It answers, from the
# server, the questions that make the role split worth having:
#   * is the application role an ordinary role (not a superuser, cannot create
#     databases or roles, cannot bypass row-level security)?
#   * can it write audit history at all (INSERT + SELECT)?
#   * can it rewrite or erase that history (UPDATE, DELETE, TRUNCATE)?
#   * can it remove the trigger that protects it (no TRIGGER privilege)?
#
# Exit status 1 on any violation, so it can gate a deployment.
set -euo pipefail

: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${POSTGRES_APP_USER:?POSTGRES_APP_USER is required}"

# psql does not interpolate `:'app_user'` inside `-c`, and the role name is
# spliced into SQL below. Only a plain, unquoted identifier is accepted, so the
# name cannot carry SQL of its own.
if [[ ! "$POSTGRES_APP_USER" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
    echo "ERROR: POSTGRES_APP_USER must be a plain SQL identifier" >&2
    exit 1
fi
APP_ROLE="$POSTGRES_APP_USER"

psql_args=(
    --no-psqlrc
    --set=ON_ERROR_STOP=1
    --username "${POSTGRES_USER:?POSTGRES_USER is required}"
    --dbname "${POSTGRES_DB}"
    --host "${PGHOST:-postgres}"
    --port "${PGPORT:-5432}"
    --tuples-only
    --no-align
    --quiet
)

echo "==> verifying grants for role '${APP_ROLE}' on '${POSTGRES_DB}' (${PGHOST:-postgres}:${PGPORT:-5432})"

failed=0
check() {
    local label="$1" expect="$2" sql="$3" got
    got="$(psql "${psql_args[@]}" <<<"$sql" | tr -d '[:space:]')"
    if [[ "$got" == "$expect" ]]; then
        echo "    ok    ${label} (${got})"
    else
        echo "    FAIL  ${label}: expected ${expect}, got '${got}'" >&2
        failed=1
    fi
}

check "not a superuser"            t "SELECT NOT rolsuper FROM pg_roles WHERE rolname = '${APP_ROLE}';"
check "cannot create databases"    t "SELECT NOT rolcreatedb FROM pg_roles WHERE rolname = '${APP_ROLE}';"
check "cannot create roles"        t "SELECT NOT rolcreaterole FROM pg_roles WHERE rolname = '${APP_ROLE}';"
check "cannot bypass row security" t "SELECT NOT rolbypassrls FROM pg_roles WHERE rolname = '${APP_ROLE}';"

check "may SELECT audit_logs"      t "SELECT has_table_privilege('${APP_ROLE}', 'audit_logs', 'SELECT');"
check "may INSERT audit_logs"      t "SELECT has_table_privilege('${APP_ROLE}', 'audit_logs', 'INSERT');"
check "cannot UPDATE audit_logs"   f "SELECT has_table_privilege('${APP_ROLE}', 'audit_logs', 'UPDATE');"
check "cannot DELETE audit_logs"   f "SELECT has_table_privilege('${APP_ROLE}', 'audit_logs', 'DELETE');"
check "cannot TRUNCATE audit_logs" f "SELECT has_table_privilege('${APP_ROLE}', 'audit_logs', 'TRUNCATE');"
check "cannot drop audit triggers" f "SELECT has_table_privilege('${APP_ROLE}', 'audit_logs', 'TRIGGER');"

# No TRUNCATE anywhere: a role that can empty a table can erase history that
# outlives the row-level rules.
truncate_tables="$(psql "${psql_args[@]}" <<SQL | tr -d '[:space:]'
SELECT count(*) FROM information_schema.tables t
WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'
  AND has_table_privilege('${APP_ROLE}', quote_ident(t.table_schema) || '.' || quote_ident(t.table_name), 'TRUNCATE');
SQL
)"
if [[ "$truncate_tables" == "0" ]]; then
    echo "    ok    no TRUNCATE privilege on any public table (0)"
else
    echo "    FAIL  TRUNCATE privilege on ${truncate_tables} public table(s)" >&2
    failed=1
fi

if [[ "$failed" -ne 0 ]]; then
    echo
    echo "ERROR: the application role is not safely constrained." >&2
    exit 1
fi

echo "OK: '${APP_ROLE}' can read and append audit history, and cannot alter it."
