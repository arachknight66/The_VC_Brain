# PostgreSQL Backup and Restore Runbook

This procedure covers the PostgreSQL product database. Free hosting is best effort; no RPO or RTO is promised. Original pitch files are stored in private Supabase Storage and are not included in this database backup. Pair the database archive with the [private storage recovery runbook](runbook_private_storage_recovery.md), and do not accept confidential pilot data until both restores have been exercised in the target environment.

## Prerequisites

- Python 3.11+ and PostgreSQL 16 client tools: `pg_dump`, `pg_restore`, and `psql`.
- GnuPG with the backup recipient's public key imported. Keep the matching private key offline or in an approved secret store; never store it beside backups.
- A dedicated database owner connection for migrations/bootstrap and a separate runtime login that is neither `SUPERUSER` nor `BYPASSRLS`.
- Encrypted backup storage with access control and retention appropriate to the organization. `VC_BRAIN_BACKUP_DIR` is a local path; move only the `.dump.gpg` and checksum pair to the protected backup destination.

## Create an encrypted backup

The custom-format `pg_dump` stream is encrypted before it is written to disk. The checksum detects transfer or storage corruption; GPG checks encrypted-message integrity when decrypting. Connection URLs are written to a temporary mode-`0600` libpq service file so database credentials do not appear in client command arguments. Run commands from the repository root; the restore also invokes the checked-in migration runner to reapply current grants.

```bash
export VC_BRAIN_BACKUP_DATABASE_URL='postgresql://backup_operator:...@db-host:5432/vcbrain?sslmode=require'
export VC_BRAIN_BACKUP_GPG_RECIPIENT='BACKUP_KEY_FINGERPRINT'
export VC_BRAIN_BACKUP_DIR='/protected/local/path/vcbrain'
scripts/backup_postgres.sh
```

The command creates a mode-`0600` `*.dump.gpg` archive and a `*.dump.gpg.sha256` checksum file. Copy both to the protected backup destination, then verify the copied checksum with `sha256sum --check`. Never copy an unencrypted dump to shared or remote storage.

## Restore into a new empty database

1. Create a new, isolated PostgreSQL 16 database with the required extension packages available on the server. Keep the target database empty: do not pre-create the `extensions` schema or install `vector`/`pg_trgm` into it, because the encrypted archive restores those schema and extension objects. Do not point this procedure at the live database.
2. Create the intended runtime login as a separate role. It must have `LOGIN`, must not be a superuser, and must not have `BYPASSRLS`.
3. Provide the GPG private key in the operator's `GNUPGHOME`. The script verifies the checksum, decrypts into a mode-`0600` temporary file, checks the archive, and refuses a non-empty target.
4. Run the restore. The confirmation must exactly match the target database name.

```bash
export VC_BRAIN_RESTORE_DATABASE_URL='postgresql://migration_owner:...@restore-host:5432/vcbrain_restore?sslmode=require'
export VC_BRAIN_RESTORE_CONFIRM_EMPTY_TARGET='vcbrain_restore'
export VC_BRAIN_RUNTIME_DB_ROLE='vc_runtime'
scripts/restore_postgres.sh /protected/path/vcbrain-YYYYMMDDTHHMMSSZ.dump.gpg
```

The restore is transactional. After loading the archive, the migration runner validates that the configured runtime role exists, is a separate login without elevated or inherited roles, and reapplies current grants. When the protected `extensions` schema exists, it grants the runtime role `USAGE` (never `CREATE`); tenant API transactions set their search path to `public, extensions, pg_temp`. The command succeeds only when the schema migration history is current and every restored tenant table (at least 36) has both RLS enabled and forced. Review migration output and compare organization, company, evaluation, evidence, artifact, and job counts against the pre-backup inventory before directing application traffic to the restored database.

## Recovery behavior and limits

- Keep the original database isolated until row counts and sampled relationships are reconciled. Do not overwrite it as part of restore.
- If checksum, GPG, archive, migration, grant, or RLS verification fails, stop and preserve both source and backup. Restore again to a fresh empty target after correcting the cause.
- Runtime API and worker connections must continue using the non-superuser runtime role. Never use the migration owner in application services.
- The script restores one database only. It does not restore provider credentials, GPG keys, environment secrets, object storage, external integrations, or free-hosting volumes.
- Run and record a restore drill before each confidential pilot and after material schema or deployment changes. Free-tier provider sleep, quota, and outage behavior remain best effort.
