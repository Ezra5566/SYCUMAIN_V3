# V3 Production Backup and Recovery Runbook

**Date:** 2026-12-09
**State:** The procedure was executed on a disposable production-shaped stack on
2026-12-09 and passed. It has **not** been executed against institutional data,
and no schedule exists yet.

---

## 1. What must be protected

Two independent pieces of state must stay consistent with each other:

1. **The database** — volume `pgdata`, dumped with `pg_dump --format=custom`.
2. **The document store** — volume `documents`, mounted at `/app/var/storage`,
   archived as a tar.gz.

The database holds a `documents` row for every stored file, with
`object_key` and `checksum_sha256`. A file without a row is an orphan; a row
without a file is a broken record. **Back them up and restore them together.**

Also small and worth keeping: `caddy_data` (certificates and internal CA).
ClamAV volumes are derived data and are not backed up.

---

## 2. How to take a backup

```bash
cd /opt/sycumain
COMPOSE_PROJECT=sycumain-v3-prod \
COMPOSE_FILE=docker-compose.prod.yml \
COMPOSE_ENV_FILE=.env.production \
BACKUP_DIR=/backup/sycumain \
./scripts/backup.sh
```

or `make backup` (which sets the same values and writes to `./backups`).

What the script does:

1. Waits for PostgreSQL to answer `pg_isready`.
2. Dumps with `pg_dump --no-owner --no-privileges` into a temporary `.part` file.
3. Refuses to continue if the dump is empty or is not a readable archive
   (`pg_restore --list`).
4. Archives the `documents` volume read-only, and refuses an unreadable archive.
5. Writes `manifest-<stamp>.sha256` with the digest of each artifact.
6. Writes `latest.txt`, which `restore.sh` reads.

Output for the rehearsal on 2026-12-09: a 253,586-byte dump, a 349-entry
archive and a manifest. Both digests verified. **[V]**

The dump contains personal data. Protect the backup directory (`umask 077` is
set by the script) and follow university data-handling policy.

---

## 3. How to verify a backup

```bash
COMPOSE_PROJECT=sycumain-v3-prod COMPOSE_FILE=docker-compose.prod.yml \
COMPOSE_ENV_FILE=.env.production BACKUP_DIR=/backup/sycumain \
./scripts/restore.sh latest
```

Verification is the default mode and is **non-destructive**:

1. Checks every digest in the manifest.
2. Restores the dump into a scratch database `school_portal_restore_verify`.
3. Reports table count, `alembic_version` rows, students, users, documents.
4. For every `documents` row, checks that the file exists in the archive and that
   its SHA-256 matches `checksum_sha256`.
5. Drops the scratch database.

It fails if there is no `alembic_version` row, no table, a missing file or a
checksum mismatch.

Rehearsal result: 64 tables, 1 revision, 0 missing, 0 mismatched. **[V]**

**A verification with zero documents proves less than one with documents.** Run
at least one verification per release against a stack that holds real document
rows, or after the first real uploads.

---

## 4. Where backups must live

| Rule | Reason |
|---|---|
| Never on the application host only | A dead disk takes the backup with it |
| Outside `/var/lib/docker` | Docker prune or reset must not touch it |
| On the campus backup server or a share | Follows university policy |
| Encrypted at rest if the policy requires | The dump holds personal data |
| Readable by two named operators | Recovery must not depend on one person |

Set `BACKUP_DIR` to the mounted destination, or copy the `backups/` directory
after every run. **REQUIRES CONFIRMATION:** the real destination, the retention
policy (proposal: 7 daily, 4 weekly, 3 monthly) and who checks it.

There is **no scheduler** in this repository. Add a cron entry or a systemd
timer, for example:

```
# /etc/cron.d/sycumain-backup
15 2 * * * root cd /opt/sycumain && COMPOSE_PROJECT=sycumain-v3-prod \
  COMPOSE_FILE=docker-compose.prod.yml COMPOSE_ENV_FILE=.env.production \
  BACKUP_DIR=/backup/sycumain ./scripts/backup.sh >> /var/log/sycumain-backup.log 2>&1
```

Then alert if no successful backup appears within 26 hours.

---

## 5. Recovery

### 5.1 Decision table

| Situation | Action | Data loss |
|---|---|---|
| One document is corrupt | re-upload it | none |
| Bad release, schema unchanged | redeploy the previous images | none |
| Bad release with a migration | fix forward with a new revision | none |
| Database corrupted | live restore of database **and** documents | up to the last backup |
| Documents volume lost | live restore of documents, then re-check rows | files since the last archive |
| Whole server lost | install, restore database and documents, verify | up to the last off-host backup |

### 5.2 Restore the database and documents together

```bash
# 1. confirm you know which backup you are using
cat /backup/sycumain/latest.txt

# 2. verify it first, always
COMPOSE_PROJECT=sycumain-v3-prod COMPOSE_FILE=docker-compose.prod.yml \
COMPOSE_ENV_FILE=.env.production BACKUP_DIR=/backup/sycumain \
./scripts/restore.sh latest

# 3. live restore, database and documents
COMPOSE_PROJECT=sycumain-v3-prod COMPOSE_FILE=docker-compose.prod.yml \
COMPOSE_ENV_FILE=.env.production BACKUP_DIR=/backup/sycumain \
./scripts/restore.sh latest --live --with-storage
```

The live mode stops the API, terminates other connections, restores, moves the
old document store aside as `/app/var/storage.pre-restore-<stamp>`, and starts
the API. It asks you to type the database name; there is no bypass.

Then:

```bash
curl -fsS https://<host>/ready
```

If the restored revision is behind the code, run the approved migration. If it is
ahead, deploy the code that matches it — do not downgrade the schema.

### 5.3 Restore only the documents

Use `--live --with-storage` only when the database is already at the matching
point in time. Otherwise you can create rows and files from different days.
There is no partial mode; restoring the pair is the safe option.

### 5.4 After a restore

1. `/ready` returns `database: ok` and `storage: ok`.
2. Sign in as an administrator.
3. Open one student record with a document and download the file. This proves
   the bytes, the checksum and the permissions together.
4. Check `audit_logs` is still append-only: an `UPDATE` must fail.
5. Record what was restored, from which backup, by whom and when.

---

## 6. Objectives

| Objective | Proposed value | Status |
|---|---|---|
| RPO (maximum data loss) | 24 h with daily backups; less only with more frequent runs | **REQUIRES CONFIRMATION** |
| RTO (time to restore) | 1–2 h for a database of this size, plus install time if the server is lost | **[A]**, measured only on a ~250 KB dump |
| Retention | 7 daily, 4 weekly, 3 monthly | **REQUIRES CONFIRMATION** |
| Verification interval | Monthly, plus once per release | proposal |

The rehearsal dump was tiny. A production database with years of records and
gigabytes of documents will restore more slowly. Measure once with real data and
replace the estimate.

---

## 7. Known gaps

1. **No schedule, no retention, no off-host copy** are configured. **[V]**
2. **Only a small rehearsal, not institutional volume.** On 2026-12-10 a
   disposable stack with 2 real document rows was backed up and verified: dump
   252,996 bytes, archive 6 entries, 64 tables restored, 0 missing objects, 0
   checksum failures. A store of thousands of files is unmeasured.
3. **The database dump is logical, not physical.** It is portable across
   PostgreSQL versions; a restore into an older server may need care.
4. **The document archive is a full tar every run.** With a large store this
   becomes slow and large. An incremental approach is future work.
5. **No restore drill on university hardware.**
6. **Accounts and secrets are not in the backup.** `SECRET_KEY` lives in
   `.env.production`; store it separately and securely, or every restored session
   and encrypted value is useless.
