# Private deck storage backup and recovery

This runbook backs up every object in the dedicated private deck bucket, including objects left by interrupted uploads. The manifest is encrypted with GPG before it reaches disk. The archive contains object keys, content types, original filenames for database-linked artifacts, byte sizes, and SHA-256 checksums. Database-linked object checksums and sizes are reconciled against `vc_artifacts` before the backup is published.

The object archive complements the PostgreSQL archive; it does not replace it. Take both during a short intake freeze so the database and bucket snapshots describe the same upload set. Keep the encrypted files and the GPG private key in separate protected locations. Never store a plaintext archive or private key beside the backup.

## Configuration

Install `requirements-api.txt` and GnuPG. Configure these variables in the operator shell:

- `VC_BRAIN_BACKUP_DATABASE_URL`: privileged, read-only PostgreSQL connection that can read artifact metadata across organizations.
- `VC_BRAIN_BACKUP_GPG_RECIPIENT`: fingerprint or email for a GPG public key whose private key is held by the recovery operator.
- `VC_BRAIN_SUPABASE_URL`, `VC_BRAIN_SUPABASE_SERVICE_KEY`, and `VC_BRAIN_STORAGE_BUCKET`: server-only credentials for the dedicated **private** bucket. The service key bypasses Storage RLS, so protect shell history, process environment, and command access.
- `VC_BRAIN_BACKUP_DIR`: optional protected output directory; defaults to `backups`.

## Create a paired backup

1. Pause new deck intake. Keep the pause active until both archives are complete.
2. Create the encrypted PostgreSQL backup using [the database recovery runbook](runbook_database_failover.md).
3. Create the encrypted object archive:

   ```bash
   python scripts/backup_private_storage.py --max-total-bytes 10737418240
   ```

4. Confirm the command reports the object and byte counts. It includes unreferenced bucket objects and refuses to publish if a database-linked object is missing or has mismatched size/checksum.
5. Protect and transfer both `.gpg` archives and their `.sha256` sidecars together. Resume intake after the pair is safely stored.

The default object limit is 10 GiB per archive and 10 MiB per object. Adjust the total only when the destination and recovery host have sufficient protected disk and network capacity. The archive is streamed into GPG; plaintext object archives are not written to disk.

## Restore

1. Restore the PostgreSQL archive into the explicitly confirmed empty recovery database using the database runbook.
2. Create or select the intended private Storage bucket. The restore command rejects public buckets and refuses to add objects that are not part of the archive; use an empty recovery bucket for the initial restore. It does not delete target objects.
3. Set the recovery API URL and server key, then restore with the GPG private key available to the current operator:

   ```bash
   python scripts/restore_private_storage.py backups/vcbrain-decks-YYYYMMDDTHHMMSS.ffffffZ.tar.gpg --confirm-restore
   ```

4. The command verifies the encrypted archive checksum, verifies GPG message integrity, and validates the entire decrypted tar stream, paths, sizes, bucket identity, and every object SHA-256 before writing objects. It validates the archive a second time during restore and uses idempotent upserts, so a partially completed restore can be retried into the same bucket.
5. Run a recovery exercise with a non-production project before confidential pilot data is accepted. Verify representative artifact downloads through the application, compare object counts/bytes to the backup output, and record the restore duration and result.

The repository has not been connected to a live Supabase project, so provider behavior and a hosted restore exercise remain unverified. A complete recovery rehearsal also needs the paired PostgreSQL and object archives; matching GPG checksums alone do not prove the two snapshots are time-aligned.
