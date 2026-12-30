# Stage A — historical examination-result import

Status: implemented, tested, awaiting review. Stage C (future-intake UI) and
Stage D (source-data migration) are out of scope and were not built.

The importer records historical examination results from a signed CSV register.
It stages, freezes, approves, applies and reverses a batch. It reuses the
accepted Stage B eligibility service and the shared result writer. It does not
calculate grades and does not change the normal examination workflow.

## Schema revision

| Item | Value |
| --- | --- |
| Revision | `c2d3e4f5a6b7` |
| Parent | `f3b7c2d9e6a1` (late enrollment authorization) |
| New tables | `examination_import_batches`, `examination_import_rows` |
| Changed table | `examination_results` (three nullable columns, one check) |
| Changed index | `uq_examination_result_current` |

`examination_results` gains `reversed_at`, `reversed_by_id` (FK `users.id`,
`RESTRICT`) and `reversal_reason`, plus `ck_examination_result_reversal`. The
partial unique index becomes:

```sql
CREATE UNIQUE INDEX uq_examination_result_current
  ON examination_results (examination_id, student_id)
  WHERE superseded_at IS NULL AND reversed_at IS NULL;
```

A reversed row leaves the index, so a corrected re-import may add one live
result while the reversed history stays in place. Two live results are still
refused by the database.

An import batch is bound to exactly one examination and one academic period.
Rows carry the parsed value, the student link, the validation outcome and, after
apply, the created `result_id`. Rows are never deleted.

## Routes

All routes are under `/api/v1/examination-imports`. The router is mounted
before `/examinations`, and its literal prefix cannot be captured by
`/examinations/{examination_id}`.

| Method | Path | Permission | Purpose |
| --- | --- | --- | --- |
| GET | `/template` | `exams.import_results` | CSV header and one example row |
| POST | `/preview?examination_id=&source_reference=` | `exams.import_results` | Validate and stage; writes no result |
| GET | `/` (`?examination_id=`) | `exams.import_results` | List batches (newest first, max 100) |
| GET | `/{batch_id}` | `exams.import_results` | Batch and row report |
| POST | `/{batch_id}/approval` | `exams.approve_result_import` | Freeze approval by a different Admin |
| POST | `/{batch_id}/apply?confirm=true&skip_invalid=` | `exams.import_results` | Atomic application |
| POST | `/{batch_id}/reversal` | `exams.import_results` | Non-destructive reversal |

`GET /examination-imports` is registered for the collection; FastAPI also serves
it at the trailing-slash form.

## Permissions

Two dedicated permissions were added:

* `exams.import_results` — preview, read, apply and reverse. Granted to
  MANAGEMENT. TEACHER and STUDENT do not receive it.
* `exams.approve_result_import` — approve a frozen batch. Effective for ADMIN
  only; the seed grants all permissions to ADMIN.

Approval also requires `ADMIN` in the actor's roles and an approver different
from the batch creator. Self-approval is refused even for an Admin.

## Flow and invariants

1. **Preview.** UTF-8 CSV (`,` `;` or tab), header aliases accepted, required
   `student_id` and `score`, optional `letter_grade`, `note`, `section_code`.
   Row limits come from `MAX_IMPORT_ROWS`. Each row is checked for parse errors,
   duplicates inside the file, a unique student number, a live result already on
   the examination, the examination's section coverage, and the Stage B
   historical eligibility rules. Results are reported per row; nothing is
   written to `examination_results`.
2. **Freezing.** `source_sha256` is the SHA-256 of the uploaded bytes.
   `preview_sha256` is the SHA-256 of canonical parsed rows (row number,
   student number, score, letter grade, note, section code), so a re-ordered or
   reformatted file with the same content has the same preview digest.
3. **Approval.** The Admin must send both digests and a reference. A mismatch is
   `409 IMPORT_DIGEST_MISMATCH`. Only `READY` batches can be approved.
4. **Apply.** Requires `APPROVED`, `confirm=true`, and a published examination is
   refused. Every valid row goes through
   `record_historical_result(..., commit=False)`; the batch, rows, results and
   audit entries commit together. An error at any row rolls everything back and
   leaves the batch `APPROVED`. Invalid rows are applied only with the explicit
   `skip_invalid=true`; they stay `ERROR` and are never silently dropped.
5. **Duplicate protection and retry.** The status check plus `FOR UPDATE` on the
   batch serialises concurrent applies: one wins, the other gets
   `409 IMPORT_NOT_APPROVED`. A duplicate live result is refused by both the
   shared writer and the partial unique index. Re-running a failed apply is
   safe: nothing was committed.
6. **Reversal.** Requires `APPLIED`, a reason of at least 10 characters and the
   source digest. A published examination, a superseded (corrected) result, an
   already reversed result or a missing row is refused. The results are marked
   `reversed_at`/`reversed_by_id`/`reversal_reason`; rows, scores and provenance
   remain, and `examination.result.reversed` plus
   `examination.import.reversed` are audited.

Audit actions: `examination.import.previewed`, `.approved`, `.applied`,
`.reversed`, plus the shared `examination.result.recorded` and
`examination.result.reversed`.

## Tests

`apps/api/tests/test_examination_import.py` — 21 tests:

* template columns; preview staging without results; row-level errors;
  published-examination refusal; collection route not captured by the UUID route
* manager cannot approve; Admin approves; digest mismatch; self-approval
* apply before approval; apply + idempotent retry; explicit skip for error rows;
  a failed apply leaves no partial result and the batch `APPROVED`
* reversal keeps rows and score; refusal after publication; refusal after
  correction; re-import beside a reversed row; duplicate live row still refused
  by the partial unique index
* teacher forbidden
* two simultaneous applies with independent sessions: one applies, one gets
  `IMPORT_NOT_APPROVED`, exactly one result exists
* approval/apply race: a result can never exist without approval

Focused suite (existing examination, Stage B and Stage A):

```
cd apps/api
./.venv/bin/python -m pytest -q \
  tests/test_examination.py \
  tests/test_examination_import.py \
  tests/test_examination_migration.py
```

Result: **77 passed** on the disposable `school_portal_test_v2` database;
`ruff check` clean.

One Stage B audit assertion now filters by actor. Committed concurrency test
audit rows are append-only and cannot be removed; the filter isolates the test
without weakening its assertion.

## Migration and recovery

Verified on disposable `school_portal_migration_check` on the test PostgreSQL
instance (full migration chain, not `create_all`):

```
alembic upgrade head      # c2d3e4f5a6b7
alembic downgrade -1      # back to f3b7c2d9e6a1
alembic upgrade head      # again, clean
```

After the cycle: revision `c2d3e4f5a6b7`, both tables present, all three result
columns present, and the index predicate is
`superseded_at IS NULL AND reversed_at IS NULL`.

Downgrade restores the previous index predicate, drops the check, FK and three
columns, then drops the row and batch tables. It does not touch any other table
and no existing result row is rewritten. A failed upgrade is transactional on
PostgreSQL; the disposable database can be dropped and recreated.

## Downgrade is prohibited after imports

A populated recovery check on disposable `school_portal_recovery_check`
(synthetic data only) showed what `downgrade -1` does after real use:

1. One batch was applied (score 81.5) and then reversed. Before downgrade the
   batch was `REVERSED` with its approval reference and reason, the row kept its
   `result_id`, the result kept score 81.5, letter `B`, note and reversal
   marker, and all five audit actions existed.
2. `alembic downgrade -1` succeeded. Both import tables disappeared, the three
   reversal columns disappeared, and both result rows remained with the same
   scores. The reversed result became an ordinary live result under the old
   index predicate.
3. `alembic upgrade head` recreated the empty tables and nullable columns. The
   database then held two live results and no batch, row, approval or reversal
   record. Provenance could not be recovered.

Therefore **never run `alembic downgrade` below `c2d3e4f5a6b7` once any import
batch exists.** It destroys batch and row provenance and reactivates reversed
results. Passing schema checks do not make that outcome acceptable.

### Previous application version on the upgraded schema

The additive schema accepted the pre-Stage-A column set: an old-shape insert
succeeded, and the old duplicate protection still refused a second live result
for the same examination and student. Reads that use only the old columns also
work. However, an old version does not know `reversed_at`; it would show a
reversed import result as a live result. Do not run the previous application
version against a database that contains a reversed batch.

### Recovery instead of downgrade

* Restore the latest backup or point-in-time snapshot into a new
  `school_portal_*` database, confirm `alembic_version = c2d3e4f5a6b7`, then
  check the batch, row and result counts before switching traffic.
* If no backup exists, use a forward-fix: add a new Alembic revision or run a
  reviewed repair script that re-marks the affected results from audit and
  known source evidence. Never "repair" by downgrading.
* Before any planned downgrade attempt, run
  `SELECT count(*) FROM examination_import_batches;` and the equivalent count
  of `reversed_at IS NOT NULL`. Any non-zero value forbids downgrade.
* The migration does not block downgrade in code. The rule is operational and
  is recorded here; a future revision may add a hard guard.

## Security verification

* Both dedicated permissions are required; TEACHER is refused (tested).
* Approval permission is Admin-only and the creator cannot approve (tested).
* Apply and reversal are refused before approval / outside `APPLIED` (tested).
* The approved content is bound to both digests; changed bytes or changed parsed
  rows are refused (tested for the source digest; the preview digest is checked
  in the same comparison).
* Results are never updated or deleted by the importer, except the reversal
  marker columns. Published and corrected results are refused (tested).
* All writes go through the existing audited writer; audit entries are
  append-only in the database.
* No grade calculation, no normal-path change, no new locale strings, no role or
  workflow changes beyond the two permissions.

## Outstanding blockers

* No signed source extract has been supplied for 2025 Fall, 2026 Spring or
  2026 Fall; V1 is not authoritative.
* The second Admin approver must be named before a real batch is approved.
* Grading rules remain undefined; the importer stores raw scores and optional
  letter grades only.
* UI for this workflow (Stage C) is not implemented by design.
