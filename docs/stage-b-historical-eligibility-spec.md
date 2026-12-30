# Stage B specification — historical examination eligibility

**Date:** 2026-12-09
**Status:** specification written before implementation, as required.
**Scope:** Stage B only. Stage A, C and D are not implemented.

This document states the exact boundary, rules, schema, permissions, routes,
tests and recovery for Stage B, and the deferred Stage A items. It incorporates
the nine safeguards in the approval message.

---

## 1. Boundary decision

Stage B is **the eligibility policy and the shared result writer only**.

| In Stage B | Not in Stage B (Stage A) |
|---|---|
| Historical eligibility resolver | CSV parsing, preview, file upload |
| Approved-batch validation object | Batch tables, approval and reversal routes |
| `record_historical_result` service function | HTTP endpoints and UI |
| Shared `_insert_result` extraction | Import report screen |
| Tests that prove the normal path is unchanged | Actual result import |

No route, table or permission is added in Stage B. That keeps the "do not
implement Stage A" instruction literal and avoids dead endpoints. The exact
Stage A schema, permissions and routes are still specified below, so the next
stage has an unambiguous contract.

**Consequence:** after Stage B, the migration service is callable and tested but
has no HTTP surface. It cannot be reached by a user. That is deliberate.

---

## 2. Eligibility rules (refinement 1)

Stage B does not reuse `_student_may_sit()`. It computes historical eligibility
independently, in `app/services/examination_migration.py`, from the records that
prove the historical relationship.

Order matters. The first failure is returned.

| # | Check | Exact condition | Code |
|---|---|---|---|
| H1 | Examination state | `status != CANCELLED` | `HIST_EXAM_CANCELLED` |
| H2 | Publication | `published_at IS NULL` | `HIST_EXAM_PUBLISHED` |
| H3 | Student | `students.id` exists | `HIST_STUDENT_NOT_FOUND` |
| H4 | Exam sections | at least one `examination_sections` row | `HIST_EXAM_HAS_NO_SECTIONS` |
| H5 | Enrollment exists | one `enrollments` row for the student in a participating section | `HIST_ENROLLMENT_NOT_FOUND` |
| H6 | Enrollment status | at least one such enrollment is `COMPLETED` | `HIST_ENROLLMENT_NOT_COMPLETED` |
| H7 | Section course | `class_sections.course_id == examinations.course_id` | `HIST_SECTION_WRONG_COURSE` |
| H8 | Section period | `class_sections.academic_period_id == examinations.academic_period_id` | `HIST_SECTION_WRONG_PERIOD` |
| H9 | Section serves an offering | `class_section_program_offerings` non-empty for the section | `HIST_SECTION_HAS_NO_OFFERING` |
| H10 | Exam offering served | when `examinations.program_offering_id` is set, every participating section (or at least the enrolled section) serves it | `HIST_SECTION_WRONG_OFFERING` |
| H11 | Admission exists | any `academic_admissions` row for the student | `HIST_ADMISSION_NOT_FOUND` |
| H12 | Admission is land/terminal | a row with `status IN (COMPLETED, WITHDRAWN, CANCELLED)` | `HIST_ADMISSION_NOT_TERMINAL` |
| H13 | Admission intake | a terminal row with `admission_intake_id == examinations.academic_period_id` | `HIST_ADMISSION_WRONG_INTAKE` |
| H14 | Admission trust | that row has `verification_status == VERIFIED` | `HIST_ADMISSION_UNVERIFIED` |
| H15 | Programme proof | see below | `HIST_PROGRAM_UNPROVEN` |

### 2.1 Programme proof (the refinement that matters)

An admission intake match alone is not enough. The student's programme must be
the programme the section teaches.

A terminal, verified admission proves it when:

1. its `admitted_program_offering_id` is in the set of offerings the student's
   section serves; **and**
2. when the examination names an offering, that offering equals
   `examinations.program_offering_id`; **and**
3. the offering belongs to the examination's academic period.

If no admission satisfies this, a placement may prove it:

- `academic_placements.academic_period_id == examinations.academic_period_id`;
- `program_offering_id` in the section's served offerings;
- equal to the examination's offering when one is set;
- `admission_id` is one of the terminal admissions for this period.

An open placement in a different current programme does **not** invalidate a
historical result. The historical proof is the admission or the placement in
that period. Current placement is not used as a negative test, because a later
programme change is normal.

If neither proof exists, the row is refused. Data is fixed in the source or the
admission workflow, never guessed.

### 2.2 What is deliberately not required

- Student lifecycle status (`ACTIVE`, `GRADUATED`, …). A historical result is a
  record of the past; a graduated student still earned it.
- A section teacher assignment. Migration is an institutional act.
- An open placement. History does not need one.
- Any change to `_student_may_sit()` or to a normal endpoint.

---

## 3. Service boundary (refinements 2 and 6)

### 3.1 Existing service, one move only

`app/services/examination.py`:

```
def _insert_result(db, examination, student, data, actor, *,
                   request=None, audit_context=None) -> dict
```

This is the existing body of `record_result` from the score check to the return
value, moved without behaviour change. `record_result` calls it. The ordinary
endpoint, its errors, its commit and its audit action are unchanged.

No keyword is added to `_student_may_sit()`. The historical policy never calls
it. There is therefore no flag that can be flipped from another call site.

### 3.2 New module

`app/services/examination_migration.py` owns:

| Symbol | Purpose |
|---|---|
| `MigrationAuthorization` | frozen approval evidence: examination id, period id, source reference, source SHA-256, preview SHA-256, creator id, approver id, status |
| `HistoricalEligibility` | outcome, code, message, evidence ids |
| `validate_authorization(authorization, examination, actor)` | refuses non-approved, self-approved, wrong examination or period, bad checksum, wrong applier |
| `resolve_historical_eligibility(db, examination, student, authorization)` | read-only H1–H15 |
| `record_historical_result(db, examination_id, data, actor, *, authorization, request=None)` | validates, resolves, then calls `_insert_result` |
| `REVERSAL_*` (Stage A) | not in Stage B |

`record_historical_result` also calls `ensure_staff(actor)`, so a Teacher is
refused even if a future caller forgets the permission check.

### 3.3 Authorization object, exact

```
@dataclass(frozen=True)
class MigrationAuthorization:
    examination_id: uuid.UUID
    academic_period_id: uuid.UUID
    source_reference: str
    source_sha256: str
    preview_sha256: str
    created_by_id: uuid.UUID
    approved_by_id: uuid.UUID
    status: str = "APPROVED"
```

Refusals:

| Code | Condition |
|---|---|
| `HIST_MIGRATION_NOT_APPROVED` | status != `APPROVED` |
| `HIST_MIGRATION_SELF_APPROVED` | `approved_by_id == created_by_id` |
| `HIST_MIGRATION_EXAM_MISMATCH` | authorization examination differs |
| `HIST_MIGRATION_PERIOD_MISMATCH` | authorization period differs |
| `HIST_MIGRATION_APPLIER_MISMATCH` | actor is not the creator |
| `HIST_MIGRATION_CHECKSUM_INVALID` | either checksum is not 64 lowercase hex |
| `HIST_MIGRATION_REFERENCE_REQUIRED` | source reference empty |

The checksum pattern is `^[0-9a-f]{64}$`. A future batch stores exactly these
values; Stage A cannot approve a different file because the digest is compared
again at apply.

### 3.4 Audit

`record_historical_result` writes the existing action
`examination.result.recorded`, with the existing fields plus:

```
"migration_source_reference": source_reference,
"migration_source_sha256": source_sha256,
"migration_preview_sha256": preview_sha256,
"migration_approver_id": str(approved_by_id),
```

No new audit action in Stage B. No score appears in a batch-level entry,
because there is no batch yet.

---

## 4. Permissions

Stage B adds none. Access is enforced by `ensure_staff` (Admin/Management) and
by the absence of any route.

Stage A adds exactly two, under the existing `examinations` group:

```python
{"codename": "exams.import_results",
 "description": "Prepare and apply a historical result import"},
{"codename": "exams.approve_result_import",
 "description": "Approve a frozen historical result import"},
```

Role grants:

| Role | `exams.import_results` | `exams.approve_result_import` |
|---|---|---|
| ADMIN | yes (all-permission rule) | yes |
| MANAGEMENT | yes | **no** |
| TEACHER | no | no |
| STUDENT | no | no |

Two-person rule, enforced in the service: the approver is a different Admin
from the creator. There is no override flag and no superuser bypass.

Permissions are seeded on every start by `seed_roles_and_permissions`, which
assigns the exact declared set. A deployment of Stage A therefore needs a
restart; no data migration is needed for permissions.

---

## 5. Database schema (Stage A, deferred)

Stage B has **no migration**. The current head is `f3b7c2d9e6a1`. Stage A adds
one revision after it.

### 5.1 New tables

`examination_import_batches`

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| examination_id | UUID | FK `examinations(id)` RESTRICT, not null, indexed |
| academic_period_id | UUID | FK `academic_periods(id)` RESTRICT, not null |
| source_name | varchar(255) | not null |
| source_reference | varchar(200) | not null |
| source_sha256 | char(64) | not null |
| preview_sha256 | char(64) | not null |
| status | varchar(20) | not null, default `READY` |
| counts_json | JSON | not null, default `{}` |
| created_by_id | UUID | FK `users(id)` RESTRICT, not null |
| approved_by_id | UUID | FK `users(id)` RESTRICT, null |
| approved_at | timestamptz | null |
| approval_reference | varchar(200) | null |
| applied_at | timestamptz | null |
| reversed_at | timestamptz | null |
| reversed_by_id | UUID | FK `users(id)` RESTRICT, null |
| reversal_reason | varchar(500) | null |
| created_at | timestamptz | not null |
| finished_at | timestamptz | null |

Checks:

```sql
CHECK (status IN ('READY','APPROVED','APPLIED','REVERSED','REJECTED'))
CHECK (
  (approved_at IS NULL AND approved_by_id IS NULL AND approval_reference IS NULL)
  OR (approved_at IS NOT NULL AND approved_by_id IS NOT NULL
      AND approval_reference IS NOT NULL AND approved_by_id <> created_by_id)
)
CHECK (
  (reversed_at IS NULL AND reversed_by_id IS NULL AND reversal_reason IS NULL)
  OR (reversed_at IS NOT NULL AND reversed_by_id IS NOT NULL
      AND reversal_reason IS NOT NULL AND status = 'REVERSED')
)
```

`examination_import_rows`

| Column | Type | Constraint |
|---|---|---|
| id | UUID | PK |
| batch_id | UUID | FK cascade, not null, indexed |
| row_number | integer | not null |
| student_number | varchar(50) | not null |
| student_id | UUID | FK `students(id)` RESTRICT, null |
| score | numeric(6,2) | null |
| letter_grade | varchar(5) | null |
| note | varchar(500) | null |
| status | varchar(20) | not null |
| outcome_code | varchar(80) | null |
| outcome_message | varchar(500) | null |
| result_id | UUID | FK `examination_results(id)` RESTRICT, null |
| created_at | timestamptz | not null |

Unique `(batch_id, row_number)`. Index `(batch_id, status)`.

### 5.2 Reversal instead of deletion (refinement 3)

No batch rollback deletes a result. Add three nullable columns to the existing
result table:

```sql
ALTER TABLE examination_results
  ADD COLUMN reversed_at timestamptz,
  ADD COLUMN reversed_by_id uuid REFERENCES users(id) ON DELETE RESTRICT,
  ADD COLUMN reversal_reason varchar(500);

ALTER TABLE examination_results ADD CONSTRAINT ck_result_reversal CHECK (
  (reversed_at IS NULL AND reversed_by_id IS NULL AND reversal_reason IS NULL)
  OR (reversed_at IS NOT NULL AND reversed_by_id IS NOT NULL
      AND reversal_reason IS NOT NULL)
);

DROP INDEX uq_examination_result_current;
CREATE UNIQUE INDEX uq_examination_result_current
  ON examination_results (examination_id, student_id)
  WHERE superseded_at IS NULL AND reversed_at IS NULL;
```

Reversal rules:

1. Refused when the examination is published.
2. Refused when any imported result was corrected (`superseded_at` set).
3. Refused when the same result is already reversed.
4. Allowed only for results created by the batch (`rows.result_id`).
5. Writes `reversed_at`, `reversed_by_id`, `reversal_reason`; keeps score,
   letter, note, recorder, timestamps and audit history.
6. Sets `batches.status = REVERSED` and writes
   `examination.result.reversed` per row plus `examination.import.reversed` once.

Impact on existing reads (must be changed together, with tests):

| Function | Change |
|---|---|
| `_results_for` | return reversed rows with `is_reversed: true`, never hide them from staff |
| `_result_count_map` | count only `superseded_at IS NULL AND reversed_at IS NULL` |
| `_eligible_students.has_result` | same live predicate |
| `publish_results` | count and publish only live results; refuse if any batch is reversed after publication (impossible by rule 1) |
| `student_examinations` | a reversed result is not shown |
| `correct_result` | refuse a reversed result |
| `_insert_result` duplicate check | treat a reversed row as not live, so a corrected re-import can be written |
| dashboard counts | use the same live predicate |

This is the only existing-table change in the whole plan. It is necessary to
reverse without deleting. It does not alter columns, constraints or behaviour
for a non-reversed result.

---

## 6. API routes (Stage A, deferred)

Separate router `routers/examination_import.py`, prefix
`/examination-imports`, included **before** `examination.router` so
`/{examination_id}` cannot capture it.

| Method | Path | Body / query | Permission |
|---|---|---|---|
| GET | `/examination-imports/template` | — | `exams.import_results` |
| POST | `/examination-imports/preview` | multipart `file`, `examination_id`, `source_reference` | `exams.import_results` |
| GET | `/examination-imports` | `examination_id`, page | `exams.import_results` |
| GET | `/examination-imports/{batch_id}` | — | `exams.import_results` |
| POST | `/examination-imports/{batch_id}/approval` | `{source_sha256, preview_sha256, approval_reference}` | `exams.approve_result_import` |
| POST | `/examination-imports/{batch_id}/apply` | `confirm=true` | `exams.import_results` |
| POST | `/examination-imports/{batch_id}/reversal` | `{reason, confirm_sha256}` | `exams.import_results` + Admin approval |

Approval rules:

- Both digests must equal the stored values; otherwise `409 CHECKSUM_MISMATCH`.
- Approver must differ from creator; otherwise `403 SELF_APPROVAL_FORBIDDEN`.
- `approval_reference` is mandatory and is stored.
- A later preview creates a new batch. A READY batch is never mutated.

Apply rules:

- Batch must be `APPROVED`.
- Stored rows are applied; no file is re-sent.
- One transaction. Any failure rolls back and leaves the batch `APPROVED`.
- Published examinations are refused.

Reversal rules: as §5.2, plus `confirm_sha256` must equal `source_sha256`.

---

## 7. Publication, correction and audit impact

| Area | Effect |
|---|---|
| Normal result recording | No change. Same function body after extraction, same errors, same audit. |
| Publication | No change in Stage B. Stage A excludes reversed results from counts and refuses reversal after publication. |
| Corrections | No change in Stage B. Stage A refuses corrections to reversed results and refuses reversal of corrected results. |
| Audit | Existing actions unchanged. New actions only in Stage A. Stage B adds fields to an existing result audit entry. |
| Student visibility | No change in Stage B. A terminal-admission student still cannot see new examinations. |

---

## 8. Test cases

Stage B (implemented and run):

1. Normal endpoint refuses a result for a `COMPLETED` admission.
2. Normal endpoint records a result for a live admission and `ENROLLED`.
3. Student `/me` still hides an examination for a terminal-admission student.
4. Historical result succeeds with verified terminal admission, `COMPLETED`
   enrollment, matching section, period and programme.
5. Refused when enrollment is `ENROLLED` only.
6. Refused when the admission intake is another period.
7. Refused when the admission is unverified.
8. Refused when the section does not serve the examination's offering.
9. Refused when the admission's offering is not served by the section.
10. Refused when the examination is published.
11. Refused when the examination is cancelled.
12. Refused when the approval is self-approved.
13. Refused when a checksum is not 64 hex characters.
14. Refused when the applying actor is not the creator.
15. Teacher is refused by `ensure_staff`.
16. Score above maximum is refused by the shared writer.
17. Duplicate live result is refused by the shared writer.
18. Audit entry carries the migration reference and both digests.

Stage A (specified, not run):

19. Preview writes staging rows and no results.
20. Approval digest mismatch is refused.
21. Apply is refused before approval.
22. Apply twice is refused.
23. Reversal keeps every result row and marks it reversed.
24. Reversal after publication is refused.
25. Reversal after a correction is refused.
26. Reversed result is excluded from counts and student view, still shown to
    staff with a reversed marker.
27. A second import for the same student is allowed after reversal.
28. Route order: `/examination-imports` is not captured by
    `/examinations/{examination_id}`.

---

## 9. Recovery

| Situation | Action |
|---|---|
| Stage B defect | Revert the commit. No schema, no data change. |
| Wrong result imported (Stage A) | Reverse the batch before publication; rows stay, results stay, audit stays. |
| Corrected result discovered | Use the existing correction endpoint. Reversal is then refused by rule 2. |
| Bad batch after publication | Not possible: reversal and apply are refused after publication. Use a correction with a reason. |
| Stage A schema rollback | Downgrade drops the two new tables, then the reversal columns and the partial index is restored. Run only on a rehearsal database. |
| Total loss | Restore the verified backup, then re-apply the migration plan. |

No procedure deletes an institutional result.

---

## 10. Isolation (refinement 8)

- Unit/API tests run only against `school_portal_test_v2` on `127.0.0.1:5434`.
  `tests/conftest.py` fails closed for any other host or database name.
- Migration checks, when Stage A exists, run against a separate disposable
  database on the same instance: `school_portal_migration_check`.
- The development database on `5435` and the production-verification stack are
  not used.
- All test records are synthetic: `EX-*` student numbers, `exam-*@test.local`
  accounts, no real names, no passport data.
- No command in Stage B runs a migration.

---

## 11. Implementation record (Stage B)

| Item | Result |
|---|---|
| New service | `apps/api/app/services/examination_migration.py` |
| Shared writer extracted | `apps/api/app/services/examination.py` (`_insert_result`; no behaviour change) |
| New tests | `apps/api/tests/test_examination_migration.py` |
| Database migration | **None in Stage B.** No table, column or index was added. |
| Permissions | **None in Stage B.** Stage A's two permissions remain a specification. |
| API routes | **None in Stage B.** The service has no HTTP surface. |
| Lint | `ruff check` passed on the three changed Python files. |
| Tests | `56 passed` for `tests/test_examination.py` + `tests/test_examination_migration.py`, on the disposable database at `127.0.0.1:5434/school_portal_test_v2`. |
| Normal path | Covered by three tests: completed admission still refused, live admission still accepted, student still cannot see the examination. |
| Data touched | Synthetic test records only. No migration ran. |

## 12. Remaining blockers

1. No signed source extract for 2025 Fall, 2026 Spring or 2026 Fall.
2. V1 is still not authoritative; its batch metadata and effect disagree.
3. The grading rules are still undefined. Stage B stores raw scores only.
4. Stage A needs an approved batch table, routes and UI before any real file can
   be imported.
5. The second Admin approver must be named before Stage A goes live.
