#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

if [[ $# -ne 1 ]]; then
  printf 'Usage: %s <encrypted-backup.dump.gpg>\n' "$0" >&2
  exit 2
fi
: "${VC_BRAIN_RESTORE_DATABASE_URL:?Set the dedicated restore-target PostgreSQL URL}"
: "${VC_BRAIN_RESTORE_CONFIRM_EMPTY_TARGET:?Set this to the exact target database name}"
: "${VC_BRAIN_RUNTIME_DB_ROLE:?Set the pre-created non-superuser runtime role name}"

archive="$(cd -- "$(dirname -- "$1")" && pwd)/$(basename -- "$1")"
checksum_file="${archive}.sha256"
script_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
expected_migration_count="$(find "$script_root/migrations/postgres" -maxdepth 1 -type f -name '*.sql' | wc -l | tr -d '[:space:]')"
for command_name in gpg sha256sum pg_restore psql python3; do
  command -v "$command_name" >/dev/null 2>&1 || {
    printf 'Required command not found: %s\n' "$command_name" >&2
    exit 127
  }
done
[[ -f "$archive" && -f "$checksum_file" ]] || {
  printf 'Backup archive or checksum file is missing.\n' >&2
  exit 1
}
service_file="$(python3 "$script_root/scripts/create_pg_service_file.py" VC_BRAIN_RESTORE_DATABASE_URL)"
temporary_dump=""
trap 'rm -f "$service_file" "${temporary_dump:-}"' EXIT
export PGSERVICEFILE="$service_file"
export PGSERVICE=vcbrain

if ! (cd -- "$(dirname -- "$archive")" && sha256sum --check --status "$(basename -- "$checksum_file")"); then
  printf 'Backup checksum verification failed.\n' >&2
  exit 1
fi

target_database="$(psql --no-psqlrc --set=ON_ERROR_STOP=1 --tuples-only --no-align \
  --command='SELECT current_database()')"
if [[ "$target_database" != "$VC_BRAIN_RESTORE_CONFIRM_EMPTY_TARGET" ]]; then
  printf 'Restore target database %q does not match the explicit confirmation %q.\n' \
    "$target_database" "$VC_BRAIN_RESTORE_CONFIRM_EMPTY_TARGET" >&2
  exit 1
fi

existing_relations="$(psql --no-psqlrc --set=ON_ERROR_STOP=1 --tuples-only --no-align \
  --command="
    SELECT count(*) FROM pg_class AS relation
    JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
    WHERE namespace.nspname = 'public'
      AND relation.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')")"
if [[ "$existing_relations" != "0" ]]; then
  printf 'Restore target must be empty; found %s public relations. No changes made.\n' \
    "$existing_relations" >&2
  exit 1
fi

temporary_dump="$(mktemp "${TMPDIR:-/tmp}/vcbrain-restore.XXXXXX.dump")"
gpg --batch --no-tty --decrypt "$archive" > "$temporary_dump"
pg_restore --list "$temporary_dump" >/dev/null
pg_restore --exit-on-error --single-transaction --no-owner --no-acl \
  --dbname='' "$temporary_dump"

# Reapply current role grants and confirm tenant protection after restore.
VC_BRAIN_MIGRATION_DATABASE_URL="$VC_BRAIN_RESTORE_DATABASE_URL" \
  VC_BRAIN_RUNTIME_DB_ROLE="$VC_BRAIN_RUNTIME_DB_ROLE" \
  python3 "$script_root/scripts/migrate_postgres.py"

verification="$(psql --no-psqlrc --set=ON_ERROR_STOP=1 --tuples-only --no-align \
  --command="
    WITH tenant_tables AS (
      SELECT relation.oid, relation.relrowsecurity, relation.relforcerowsecurity
      FROM pg_class AS relation
      JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
      JOIN pg_tables AS table_info ON table_info.tablename = relation.relname
      WHERE namespace.nspname = 'public'
        AND table_info.schemaname = 'public'
        AND relation.relname LIKE 'vc_%'
        AND relation.relname NOT IN ('vc_schema_migrations', 'vc_platform_budget',
                                     'vc_platform_usage_reservations')
    )
    SELECT (SELECT count(*) FROM vc_schema_migrations)::text || ':' ||
           count(*)::text || ':' ||
           count(*) FILTER (WHERE relrowsecurity AND relforcerowsecurity)::text
    FROM tenant_tables")"
IFS=: read -r migration_count tenant_table_count forced_rls_count <<< "$verification"
# Require every migration shipped with this checkout and forced RLS on all
# tenant tables. The 36-table floor detects a partial older restore while
# allowing future tenant-scoped tables to be added without a brittle exact count.
if [[ ! "$migration_count" =~ ^[0-9]+$ || "$migration_count" -lt "$expected_migration_count" \
   || ! "$tenant_table_count" =~ ^[0-9]+$ || "$tenant_table_count" -lt 36 \
   || "$forced_rls_count" != "$tenant_table_count" ]]; then
  printf 'Restore verification failed (migrations=%s tenant_tables=%s forced_rls=%s).\n' \
    "$migration_count" "$tenant_table_count" "$forced_rls_count" >&2
  exit 1
fi

printf 'Restore verified: %s migrations and forced RLS on %s tenant tables.\n' \
  "$migration_count" "$forced_rls_count"
