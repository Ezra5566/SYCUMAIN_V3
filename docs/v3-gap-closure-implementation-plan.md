# V3 focused gap-closure implementation plan

**Date:** 2026-12-09
**Status:** planning only. Nothing below is implemented. No file outside this
document was changed. No database record, schema, flag or container was touched.

**Basis:** the read-only assessment in
`docs/institutional-data-migration-audit.md`,
`docs/examination-results-migration-capability.md` and
`docs/future-intake-lifecycle-capability.md`. This document does not repeat that
audit. It turns four agreed gaps into small, reversible changes. The Alembic
head is `f3b7c2d9e6a1` (late enrollment authorization); the new revision
comes after it. The examinations table itself was created by `f3c4d5e6f7a8`.

**Stage B is implemented.** The exact eligibility, schema, permission, route,
test and recovery contract is in `docs/stage-b-historical-eligibility-spec.md`.
Where this plan and that specification differ, the specification wins.

**Scope guard:** the examination module, admission rules, grading rules and
deployment architecture are not replaced. The plan adds one import channel, one
guarded eligibility path, and three screens that call endpoints that already
exist.

---

## 1. Priority and dependency sequence

| Order | Item | Class | Depends on | Size |
|---|---|---|---|---|
| 1 | B. Historical eligibility boundary | **P0 blocker** for historical results | nothing | S |
| 2 | A. Examination result import | **P0 blocker** for historical results | B | M |
| 3 | C1. Section enrollment screen | **P1 pilot blocker** for a normal intake | nothing | S |
| 4 | C2. Assessment and grade screens | **P1** if assessments are in pilot scope | nothing | M |
| 5 | D. Source templates and signed extracts | **P0 external blocker** | university action | S (templates) |
| 6 | XLSX read, multi-exam files, result CSV export, transcript | **P2 enhancement**, after pilot | A | M |

Rules:

- B comes before A. The importer must not invent its own eligibility rule.
- A is the only new import channel. It calls the existing result writer.
- C1 and C2 are independent of A and B. They can ship first.
- No stage starts until its source data and approvals exist. The templates can
  be issued before any code.

**Not in this plan:** a grading engine, a transcript, a general migration
platform, a second timetable importer, a new admission workflow, or changes to
V1.

---

## 2. Work item B — historical admission eligibility

### 2.1 The defect, stated exactly

`services/examination.py :: record_result` checks eligibility through
`_student_may_sit()`. That predicate requires a live admission episode
(`PENDING`, `ADMITTED`, `ACTIVE`) or no admission row at all.

A student whose admission is `COMPLETED`, `WITHDRAWN` or `CANCELLED` therefore
cannot receive a result, even for a paper sat in 2025. This is correct for a new
examination and wrong for a historical record.

### 2.2 The smallest safe boundary

Add a second, explicit eligibility function. Do not change the meaning of the
existing one.

```
# app/services/examination.py

def _student_may_sit(*, require_live_admission: bool = True):
    ...
    if require_live_admission:
        return and_(..., or_(~has_admission, has_live_admission))
    return and_(Student.status == ACTIVE, ~contradicted_by_placement)
```

All existing call sites keep the default. Only the historical path passes
`require_live_admission=False`.

Add a new service function:

```
def record_historical_result(
    db, examination_id, data, actor, *, batch, request=None
) -> dict:
```

It must refuse unless **all** of these are true:

1. The actor holds `exams.import_results`.
2. The batch exists, is `APPROVED`, and names this examination.
3. The batch's stored `source_sha256` matches the bytes that were approved.
4. The examination is not `CANCELLED` and not published.
5. The student's enrollment in a participating section is `COMPLETED`.
   `ENROLLED` is refused on this path, so the historical route cannot be used
   for a current student.
6. The student has an admission with `status` in
   (`COMPLETED`, `WITHDRAWN`, `CANCELLED`), `verification_status = VERIFIED`,
   and `admission_intake_id == examination.academic_period_id`.
7. The student's programme is proved: the verified admission's
   `admitted_program_offering_id`, or a placement in the same period, is an
   offering the section actually serves and matches the examination's offering
   when one is set. Section, course and period are checked explicitly.
8. The existing placement check is **not** used as a negative test. A later
   programme change is normal; the historical proof is the admission or the
   placement in that period.

The normal `record_result` path is unchanged: it still requires a live
admission, still requires `ENROLLED` or `COMPLETED`, and still refuses a
terminal episode.

### 2.3 Shared write, not a second writer

Extract the insert-and-audit block of `record_result` into a private
`_insert_result(db, examination, student, data, actor, *, audit_context)`.
Both public functions call it. There is one row shape, one score ceiling check,
one duplicate check, one partial unique index and one audit action
(`examination.result.recorded`). The historical path adds
`context["import_batch_id"]`; it does not add a new result table or a new
grading rule.

### 2.4 Authorization and separation of duties

Two new permissions in `app/permissions/constants.py`:

| Permission | Admin | Management | Teacher | Student |
|---|---|---|---|---|
| `exams.import_results` | yes (all) | yes | no | no |
| `exams.approve_result_import` | yes (all) | **no** | no | no |

Rules enforced in the service, not the UI:

- The batch creator cannot approve it (`approved_by_id != created_by_id`).
- Apply requires an approved batch. There is no "apply and approve" call.
- Any change to the file produces a new batch; the checksum is immutable.

Consequence to state to the university: with one Admin account, a Management
operator prepares and the Admin approves. If no second authorized person exists,
the feature is blocked by design. Do not relax this to save a step.

### 2.5 Audit mechanism

| Action | When | Context |
|---|---|---|
| `examination.import.previewed` | staging written | batch id, exam id, rows, counts, checksum |
| `examination.import.approved` | Admin approval | batch id, reference |
| `examination.result.recorded` | each row applied | existing fields + `import_batch_id` |
| `examination.import.applied` | batch commit | counts, batch id, checksum |
| `examination.result.reversed` | each reversed result | result id, batch id, reason |
| `examination.import.reversed` | batch reversal | batch id, result count, reason |

No score, letter or student name goes into the batch-level audit context. The
per-result audit already names the student id; that is the existing pattern.

### 2.6 Files

| File | Change |
|---|---|
| `apps/api/app/services/examination.py` | add keyword to `_student_may_sit`; extract `_insert_result`; add `record_historical_result` |
| `apps/api/app/permissions/constants.py` | two permissions; grant rules |
| `apps/api/tests/test_examination.py` | regression tests for unchanged live eligibility |
| `apps/api/tests/test_examination_import.py` | historical eligibility tests (new) |

No database migration. No model change.

### 2.7 Compatibility, security, risk

- **Backward compatible:** default argument preserves every existing call site.
  No existing endpoint changes behaviour.
- **Security:** the new path needs two permissions and an approved batch pinned
  to one examination and one period. It cannot be reached from the normal
  result endpoint.
- **Main risk:** someone later calls `_student_may_sit(False)` from a listing
  query and widens student visibility. Mitigate: make the parameter
  keyword-only (it is), add a comment at the definition, and add a test that
  lists a terminal-admission student's examinations and expects none.
- **Second risk:** a completed admission from a different intake is used to
  justify a result. Mitigate: rule B6 compares `admission_intake_id` with the
  examination period, not just the status.

### 2.8 Acceptance criteria

- [ ] Normal result recording still refuses a `COMPLETED` admission
      (`EXAM_STUDENT_NOT_ELIGIBLE`).
- [ ] Normal recording still accepts an `ENROLLED` student with a live
      admission.
- [ ] Historical recording succeeds only with an approved batch, matching
      period, `COMPLETED` enrollment, terminal admission and the import
      permission.
- [ ] A teacher without the import permission cannot use the historical path.
- [ ] Student `/me` visibility is unchanged for terminal-admission students.
- [ ] Audit contains one batch action per stage and one per-result entry with
      the batch id.

---

## 3. Work item A — controlled historical result import

### 3.1 Shape

One new channel, modelled on the academic import batch and the housing
preview/apply contract. **One batch = one examination.** The operator selects
the examination; every row is a student result for it.

Why batch-bound: the examination already fixes the period, course, offering and
participating sections. Matching those per row would add four ways to get it
wrong. A later multi-exam file is a P2 enhancement.

### 3.2 File format (CSV, UTF-8)

| Column | Required | Rule |
|---|---|---|
| `student_id` | yes | student number; must resolve to exactly one student |
| `score` | yes | decimal, ≥ 0, ≤ the examination's `max_score` when set |
| `letter_grade` | no | ≤ 5 characters, stored as typed. No derivation. |
| `note` | no | ≤ 500 characters |
| `section_code` | no | when present, must match a participating section; used as a cross-check |

Aliases follow the existing importers (`student number`, `student no`,
`matriculation`). A template download ships with the feature.

**CSV, not XLSX, in stage 1.** The project has no spreadsheet reader
(`openpyxl`/`pandas` are absent) and adding one changes dependencies and the
lockfile, which this stage does not authorize. The office exports or saves as
UTF-8 CSV. XLSX is P2.

Limits reuse `MAX_IMPORT_ROWS=500` and `MAX_IMPORT_SIZE_MB=5`. A batch above the
row cap is refused with a clear code, not truncated.

### 3.3 States

```
DRAFT?  no.  preview -> READY -> APPROVED -> APPLIED
                                  |            |
                                  |            +-> REVERSED
                                  +-> REJECTED (expired / superseded)
```

- `READY`: staged rows exist, nothing written to results.
- `APPROVED`: Admin signed, checksum frozen.
- `APPLIED`: every row committed in one transaction.
- `REVERSED`: results created by this batch are marked reversed and kept; the
  batch is kept.

### 3.4 Endpoints

Fixed routes must be declared **before** `/{examination_id}` in
`routers/examination.py`, or use the prefix `/examination-imports`. The existing
`main.py` comment about `/students/import` versus `/students/{id}` is the same
hazard. Recommended: a separate router `routers/examination_import.py` with
prefix `/examination-imports`, included before `examination.router`.

| Method | Path | Permission |
|---|---|---|
| GET | `/examination-imports/template` | `exams.import_results` |
| POST | `/examination-imports/preview` (multipart: file, examination_id, source_reference) | `exams.import_results` |
| GET | `/examination-imports?examination_id=` | `exams.import_results` |
| GET | `/examination-imports/{batch_id}` | `exams.import_results` |
| POST | `/examination-imports/{batch_id}/approval` | `exams.approve_result_import` |
| POST | `/examination-imports/{batch_id}/apply?confirm=true` | `exams.import_results` |
| POST | `/examination-imports/{batch_id}/reversal` | `exams.import_results` + Admin approval |

Apply takes no file. It applies the stored, approved rows byte-for-byte, so the
approved checksum is the applied checksum.

### 3.5 Validation order (preview, no result writes)

1. File readable, header present, row count within limits, checksum recorded.
2. Examination resolves; not cancelled; **not published**. A published
   examination cannot take a batch: new scores would appear to students without
   a publication decision.
3. Every row: student resolves by number; enrollment exists in a participating
   section; the eligibility rule of item B applies, with the outcome recorded,
   not raised. Historical rows are `VALID` only when all B conditions hold.
4. Duplicate student inside the file → `ERROR`.
5. Existing live result for that student → `SKIPPED`
   (`EXAM_RESULT_ALREADY_RECORDED`). Existing corrections are never replaced.
6. Any `ERROR` row aborts the apply unless the operator explicitly chooses
   "apply valid rows" (same contract as the student importer).

### 3.6 Apply, retry and duplicates

- One transaction. Any integrity error rolls the whole batch back; the batch
  stays `APPROVED` and can be re-applied after the cause is fixed.
- Re-running an applied batch is refused (`IMPORT_BATCH_ALREADY_APPLIED`).
- Re-running the same file after a reversal creates a new batch; the shared
  writer ignores reversed rows when it checks for a live duplicate.
- A student who gained a result by another route after preview is reported
  `SKIPPED` at apply time, not overwritten.

### 3.7 Reversal (never deletion)

A batch is never rolled back by deleting results. Reversal marks the result and
keeps every row, score, recorder, timestamp and audit entry.

Allowed only when **all** are true:

1. batch is `APPLIED`;
2. the examination is not published;
3. no result created by the batch has been superseded (corrected).

Then set `examination_results.reversed_at`, `reversed_by_id` and
`reversal_reason` on each imported result, set the batch to `REVERSED`, and
write one `examination.result.reversed` audit entry per row plus
`examination.import.reversed` once. The partial unique index excludes reversed
rows, so a later corrected import can coexist. Reversed results are hidden from
student views and counts but stay visible to staff with a reversed marker.
Any other situation is refused; the compensating action is the normal
correction endpoint.

### 3.8 Files and schema

**New files**

| File | Purpose |
|---|---|
| `apps/api/app/models/examination_import.py` | two models |
| `apps/api/alembic/versions/<new>_examination_imports.py` | one revision, two new tables |
| `apps/api/app/schemas/examination_import.py` | report and row schemas |
| `apps/api/app/services/examination_import.py` | parse, validate, apply, reverse |
| `apps/api/app/routers/examination_import.py` | the seven routes |
| `apps/api/tests/test_examination_import.py` | importer tests |
| `apps/web/src/components/examinations/import-results-dialog.tsx` | UI |
| `apps/web/src/app/[locale]/.../examinations/page.tsx` | add the dialog |

**Changed files**

`app/models/__init__.py` (import the models), `app/main.py` (router order),
`app/services/examination.py` (item B), `app/permissions/constants.py`,
`apps/web/src/lib/examination-api.ts`, `apps/web/src/types/examination.ts`,
five locale files (`en`, `zh`, `ar`, `ru`, `fr`).

### 3.9 Database migration

Required: one Alembic revision with two new tables and one additive change to
the existing result table (reversal columns, a check constraint and a replacing
partial unique index). No existing column is dropped or rewritten. See
`docs/stage-b-historical-eligibility-spec.md` §5 for the exact DDL.

| Column | Type | Note |
|---|---|---|
| id | UUID PK | |
| examination_id | UUID FK `examinations.id` RESTRICT | indexed |
| academic_period_id | UUID FK `academic_periods.id` RESTRICT | denormalized period guard |
| source_name | varchar(255) | original file name |
| source_sha256 | char(64) | immutable checksum |
| source_reference | varchar(200) | office register reference |
| status | varchar(20) | `READY/APPROVED/APPLIED/REVERSED/REJECTED` |
| counts_json | JSON | totals per outcome |
| created_by_id | UUID FK `users.id` RESTRICT | |
| approved_by_id | UUID FK `users.id` RESTRICT, nullable | must differ from creator |
| approved_at | timestamptz nullable | |
| approval_reference | varchar(200) nullable | signed register reference |
| applied_at / finished_at | timestamptz nullable | |
| created_at | timestamptz | |

Check constraint: `approved_by_id IS NULL OR approved_by_id <> created_by_id`.

`examination_import_rows`

| Column | Type | Note |
|---|---|---|
| id | UUID PK | |
| batch_id | UUID FK cascade | indexed |
| row_number | integer | |
| student_number | varchar(50) | as supplied |
| student_id | UUID FK `students.id` RESTRICT, nullable | resolved |
| score | numeric(6,2) nullable | |
| letter_grade | varchar(5) nullable | |
| note | varchar(500) nullable | |
| status | varchar(20) | `VALID/IMPORTED/SKIPPED/ERROR` |
| outcome_code | varchar(80) nullable | stable code, translated in the UI |
| outcome_message | varchar(500) nullable | |
| result_id | UUID FK `examination_results.id` RESTRICT, nullable | set on apply |
| created_at | timestamptz | |

Constraints: unique `(batch_id, row_number)`; index `(batch_id, status)`.

**Downgrade:** drop the two tables. No existing table is altered, so a
downgrade cannot damage institutional data. Code rollback plus restart restores
the previous permission set (roles are re-seeded from `ROLE_PERMISSIONS`).

**Backward compatibility:** additive only. The schema revision must be applied
before the new router serves traffic. Old application code ignores the tables.

### 3.10 Security

- Preview and apply are data-changing only at apply; staging rows are personal
  data (student number and score). Treat the table as sensitive: no endpoint
  returns rows to a user without `exams.import_results`.
- The file is held in memory and parsed; it is not written to the document
  store. No passport or immigration data is accepted by this channel.
- Audit context carries ids and counts, never scores in bulk.
- Rate and size limits reuse the existing import settings.
- Apply is idempotent at batch level and refuses after publication.

### 3.11 Tests required

| Test | Expectation |
|---|---|
| preview with a valid file | `READY`, zero result rows |
| preview with an unknown student | `ERROR`, apply refused |
| preview with a duplicate student | second row `ERROR` |
| preview of a published examination | `422`, no batch |
| apply before approval | `409 IMPORT_NOT_APPROVED` |
| approval by the creator | `403` |
| approval by Admin who did not create | `APPROVED` |
| apply by a teacher | `403` |
| apply with a changed checksum | `409` |
| apply twice | `409` |
| terminal admission, right period, `COMPLETED` enrollment | imported |
| terminal admission, wrong period | `ERROR` |
| live admission, `ENROLLED` | imported (normal rule) |
| normal result endpoint for a terminal admission | still refused |
| apply any `ERROR` row without skip | aborted, zero results |
| reversal before publication | rows kept, results marked reversed, batch `REVERSED` |
| reversal after publication | refused |
| reversal after a correction | refused |
| audit entries | one per stage plus one per result |

### 3.12 Acceptance criteria

- [ ] A 500-row file for one examination produces a row report and writes
      nothing at preview.
- [ ] Apply requires an Admin approval by a different user and a reference.
- [ ] Every applied result exists through the same table, constraints and audit
      action as a manually entered result.
- [ ] No score is computed, derived or invented.
- [ ] A second apply is refused; a reversal keeps every row and is audited.
- [ ] Existing result corrections remain intact and are never overwritten.

### 3.13 Regression risks

| Risk | Control |
|---|---|
| Import route captured by `/{examination_id}` | separate prefix, router order test |
| Eligibility widening leaks into listings | default parameter, tests on `/me` and detail |
| Partial batch written | one transaction, staged rows separate |
| Approved file swapped | checksum stored at preview and re-checked at apply |
| Rollback removes data students saw | refuse when published or corrected |
| Permission re-seed surprises a deployment | documented restart step; exact-set seeding already exists |

---

## 4. Work item C — future-intake screens

Servers already enforce scope. These screens call existing endpoints. No
business rule moves into the client.

### 4.1 C1 — Section enrollment screen

**Status: implemented (Stage C1).** The contract and evidence are in
`docs/stage-c1-section-enrollment-spec.md`. No API, permission or migration
change was needed; C2 was not started.

**Reuse:** `POST/GET /academics/classes/{id}/enrollments`,
`POST .../{enrollment_id}/drop`, `enrollStudent()`, `dropEnrollment()`,
`listEnrollments()`, `studentApi.listStudents({search})`, and the existing
`_require_class_records_access` and `academic.manage_enrollment` rules
(Admin and Management; teachers are refused).

Earlier-intake enrollment already requires
`authorization_reason` (+ optional reference). The screen must show those
fields when the section's period is earlier than the current active period, and
send them. The server decides; the form must not pre-approve.

**New file:** `apps/web/src/components/academics/class-enrollments-dialog.tsx`
**Changed:** `app/[locale]/.../academics/page.tsx`, `lib/academic-api.ts`
(only if a list function is missing), locale files.

**No migration. No API change.**

**Tests:** component-level or e2e: search a student by number, enroll, see the
row, drop, see the status; a Teacher does not see the trigger; a missing
authorization reason for an earlier intake shows the server's refusal code.

### 4.2 C2 — Assessment and grade screens

**Reuse:** `GET/POST/PATCH /academics/classes/{id}/assessments`,
`GET/POST/PATCH .../grades`, the existing `academic.manage_classes`,
`grades.edit` and `academic.view` checks, and `_require_class_records_access`.

One dialog with two tabs, opened from a section row:

- **Assessments** (Admin/Management only): name, type, max score, weight,
  due date. This does not compute a course mark.
- **Grades** (Admin/Management, and Teachers for assigned sections): pick an
  assessment, pick a student from the roster, enter score, letter grade, note.
  A correction goes through the update endpoint and keeps history.

**New file:** `apps/web/src/components/academics/class-records-dialog.tsx`
**Changed:** `app/[locale]/.../academics/page.tsx`, `lib/academic-api.ts`
(add the six functions that are missing), `types/academic.ts`, locale files.

**No migration. No API change.**

**Tests:** e2e for create assessment → record grade → correct grade → history
visible; Teacher limited to an assigned section; Student cannot open the
dialog.

### 4.3 Future period creation

Already works: `PeriodDialog` requires start and end dates, defaults to
`PLANNED`, and the server refuses `FUTURE_INTAKE_CANNOT_BE_ACTIVE`. No change
is proposed. 2027 Spring will not be created in this stage.

**Permissions check:** Admin and Management hold `academic.manage_periods`,
`academic.manage_classes`, `academic.manage_enrollment` and
`grades.edit`. Teachers hold `grades.edit` only, scoped by the server. Students
hold none of these. No role change is proposed beyond the two examination
permissions in item B.

### 4.4 Acceptance criteria

- [ ] Admin/Management can enroll and drop a student from the UI.
- [ ] Earlier-intake enrollment is refused without a reason, and the reason is
      stored and audited.
- [ ] Admin/Management can create an assessment and record a grade.
- [ ] A Teacher can record a grade only for an assigned section.
- [ ] A Student sees no assessment or grade screen.
- [ ] Five locales have the new strings; Arabic renders right to left.

---

## 5. Work item D — source data

No signed extract exists. V1 is not authoritative: its one applied batch claims
3 periods and 33 sections and applied 1 and 9. That discrepancy is unresolved.

### 5.1 Templates to issue now (no code)

| Template | Columns | Owner |
|---|---|---|
| Examination result register | `student_id, score, letter_grade, note, section_code` (one file per examination) | Examinations office |
| Enrollment confirmation | `student_id, section_code, status, enrolled_on` | Registrar |
| Admission decision record | `student_id, admission_intake, status, decided_on, reference` | Admissions |
| Examination schedule | `course_code, section_code, examination_type, exam_date, start_time, end_time, room, max_score` | Examinations office |

The result template is useful even before the importer ships: the office can
clean its data and sign it.

### 5.2 Official records required per intake

For each of 2025 Fall, 2026 Spring and 2026 Fall:

1. The signed result register per course and section, with max score, letter
   grade (if used), and the original publication date.
2. The registrar's section enrollment list, with final status.
3. The admission decision list, with original intake and final status.
4. The official examination schedule.
5. A named signer and a SHA-256 checksum recorded outside the file.

### 5.3 Matching rules

- Student: exact student number. No name matching.
- Intake and program: taken from the selected examination and the student's
  admission, never typed per row.
- Course: taken from the examination.
- Assessment: the examination itself. Section assessments are not reconstructed
  by this importer.
- A row that fails any match is an error, not a guess.

### 5.4 Remaining blocker

The absence of signed extracts stays a migration blocker. The importer must not
run on invented, sample or V1-derived results in production. A rehearsal
database with synthetic rows is the only place to test it.

---

## 6. Test strategy

| Level | What | Where |
|---|---|---|
| Unit/service | eligibility boundary, import validation, reversal rules | `tests/test_examination_import.py` (new) |
| Regression | existing examination behaviour unchanged | `tests/test_examination.py` (add cases) |
| API | permission matrix, route order, error codes | new import tests |
| Data | batch checksum, duplicate and retry | new import tests |
| Frontend | enrollment, assessment, grade dialogs | e2e spec in `apps/web/e2e/` |
| Accessibility | dialogs, RTL, keyboard | existing e2e/axe pattern |
| Migration | upgrade then downgrade on a rehearsal database | manual, recorded |

Minimum gate before merge: the new test file, the existing examination suite,
and the existing academic suite. No broad suite re-run for this change alone.

No test is run in this planning stage.

---

## 7. Rollback and recovery

| Stage | Rollback | Recovery if rollback is impossible |
|---|---|---|
| B | code revert; seeds restore permissions on restart | none needed; no data change |
| A (tables) | `alembic downgrade -1` drops the two new tables | no existing table is touched |
| A (applied batch) | batch reversal before publication/correction; rows and audit stay | corrections through the normal endpoint; audit stays |
| A (permissions) | code revert + restart re-syncs roles | — |
| C1 / C2 | revert the UI commit; APIs stay | enrollment/drop and grade history already audited |

Backups: take one before the first apply in each environment and verify a
restore, following `docs/v3-production-backup-and-recovery-runbook.md`.

---

## 8. Decisions required before implementation

1. **Approve item B's boundary.** Historical eligibility is a separate,
   permissioned path that requires a terminal admission in the same intake and a
   `COMPLETED` enrollment. Yes or no.
2. **Approve the two-person rule.** One user prepares, a different Admin
   approves with a reference. Confirm that a second authorized person exists.
3. **Confirm one examination per import batch.** A multi-exam file is a later
   enhancement.
4. **Confirm CSV-only for stage 1.** XLSX would add a dependency.
5. **Confirm that imports are refused after publication.** Recommended.
6. **Confirm the rollback window:** before publication and before any
   correction.
7. **State the grading rules, or state that only raw scores are migrated.**
8. **Name the signer and the source for each intake.** No code can proceed past
   rehearsal without this.
9. **Decide if C2 is in pilot scope.** If not, C1 alone closes the intake gap.

---

## 9. What happens on authorization

If items 1–6 are approved:

1. Implement B with tests. Stop for review.
2. Implement A (schema, service, router, UI) with tests. Stop for review.
3. Implement C1. Stop for review.
4. Implement C2 only if approved.
5. Rehearse on a synthetic database. Do not import real data.

Each stage is a separate authorization. Nothing in this plan is implemented
yet. No commit, push, tag, release or deployment will be made.
