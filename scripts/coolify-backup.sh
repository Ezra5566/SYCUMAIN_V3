#!/usr/bin/env bash
#
# Back up a Coolify-deployed SYCUMAIN V3 stack that uses host bind mounts.
#
#   COMPOSE_PROJECT=sycumain-prod \
#   COMPOSE_ENV_FILE=/srv/sycu/management/prod/compose/prod.env \
#   UPLOADS_PATH=/srv/sycu/management/prod/uploads \
#   BACKUP_DIR=/srv/sycu/backups/management/prod \
#   ./scripts/coolify-backup.sh
#
# What it captures (written to BACKUP_DIR with a SHA-256 manifest):
#   1. PostgreSQL custom-format dump of POSTGRES_DB (run inside the postgres
#      container, streamed to the host).
#   2. A tar.gz of the host uploads bind-mount directory.
#
# Run it on the Coolify server (the host that owns the bind mounts). The dump
# is never stored inside the container or beside the database files.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="${COMPOSE_FILE:-$ROOT/docker-compose.coolify.yml}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:?COMPOSE_PROJECT is required}"
COMPOSE_ENV_FILE="${COMPOSE_ENV_FILE:?COMPOSE_ENV_FILE is required}"
UPLOADS_PATH="${UPLOADS_PATH:?UPLOADS_PATH is required}"
BACKUP_DIR="${BACKUP_DIR:?BACKUP_DIR is required}"

[[ "$COMPOSE_FILE" = /* ]] || COMPOSE_FILE="$ROOT/$COMPOSE_FILE"
[[ -d "$UPLOADS_PATH" ]] || { echo "ERROR: uploads directory not found: $UPLOADS_PATH" >&2; exit 1; }

umask 077
mkdir -p "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DB_TMP="$BACKUP_DIR/.db-$STAMP.part"
DB_FINAL="$BACKUP_DIR/db-$STAMP.dump"
ST_TMP="$BACKUP_DIR/.uploads-$STAMP.part"
ST_FINAL="$BACKUP_DIR/uploads-$STAMP.tar.gz"
MANIFEST="$BACKUP_DIR/manifest-$STAMP.sha256"
trap 'rm -f "$DB_TMP" "$ST_TMP"' EXIT

compose=(
  docker compose
  -p "$COMPOSE_PROJECT"
  --env-file "$COMPOSE_ENV_FILE"
  -f "$COMPOSE_FILE"
)

fail() { echo "ERROR: backup failed: $1" >&2; exit 1; }

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

echo "==> waiting for PostgreSQL"
ready=0
for _ in $(seq 1 60); do
  if "${compose[@]}" exec -T postgres \
    sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1; then
    ready=1
    break
  fi
  sleep 1
done
[[ "$ready" -eq 1 ]] || fail "PostgreSQL did not become ready"

echo "==> dumping the database"
if ! "${compose[@]}" exec -T postgres \
  sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner --no-privileges' \
  >"$DB_TMP"; then
  fail "pg_dump exited without a usable dump"
fi
[[ -s "$DB_TMP" ]] || fail "database dump is empty"
"${compose[@]}" exec -T postgres pg_restore --list <"$DB_TMP" >/dev/null 2>&1 \
  || fail "dump is not a readable PostgreSQL archive"
mv "$DB_TMP" "$DB_FINAL"

echo "==> archiving uploads ($UPLOADS_PATH)"
tar -czf "$ST_TMP" -C "$UPLOADS_PATH" . || fail "could not archive $UPLOADS_PATH"
tar -tzf "$ST_TMP" >/dev/null 2>&1 || fail "uploads archive is not readable"
mv "$ST_TMP" "$ST_FINAL"

{
  echo "sha256 $(basename "$DB_FINAL") $(sha256_of "$DB_FINAL")"
  echo "sha256 $(basename "$ST_FINAL") $(sha256_of "$ST_FINAL")"
} >"$MANIFEST"

cat >"$BACKUP_DIR/latest.txt" <<EOF
database=$DB_FINAL
storage=$ST_FINAL
manifest=$MANIFEST
created=$STAMP
EOF

echo
echo "Backup complete:"
echo "  database: $(basename "$DB_FINAL") ($(wc -c <"$DB_FINAL" | tr -d ' ') bytes)"
echo "  uploads:  $(basename "$ST_FINAL")"
echo "  manifest: $(basename "$MANIFEST")"
