#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

: "${VC_BRAIN_BACKUP_DATABASE_URL:?Set the privileged PostgreSQL backup URL}"
: "${VC_BRAIN_BACKUP_GPG_RECIPIENT:?Set a GPG public-key recipient for encrypted backups}"

for command_name in pg_dump gpg sha256sum python3; do
  command -v "$command_name" >/dev/null 2>&1 || {
    printf 'Required command not found: %s\n' "$command_name" >&2
    exit 127
  }
done

backup_dir="${VC_BRAIN_BACKUP_DIR:-backups}"
mkdir -p "$backup_dir"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$backup_dir/vcbrain-${timestamp}.dump.gpg"
temporary_archive="$(mktemp "$backup_dir/.vcbrain-backup.XXXXXX")"
temporary_checksum="${temporary_archive}.sha256"
service_file="$(python3 scripts/create_pg_service_file.py VC_BRAIN_BACKUP_DATABASE_URL)"
trap 'rm -f "$temporary_archive" "$temporary_checksum" "$service_file"' EXIT

export PGSERVICEFILE="$service_file"
export PGSERVICE=vcbrain
pg_dump --format=custom --no-owner --no-acl \
  | gpg --batch --yes --no-tty --trust-model always \
      --recipient "$VC_BRAIN_BACKUP_GPG_RECIPIENT" --encrypt > "$temporary_archive"

if [[ ! -s "$temporary_archive" ]]; then
  printf 'Encrypted backup is empty; refusing to publish it.\n' >&2
  exit 1
fi

digest="$(sha256sum "$temporary_archive" | cut -d ' ' -f 1)"
printf '%s  %s\n' "$digest" "$(basename "$archive")" > "$temporary_checksum"
mv -- "$temporary_archive" "$archive"
mv -- "$temporary_checksum" "${archive}.sha256"
trap - EXIT
printf 'Encrypted PostgreSQL backup created: %s\n' "$archive"
