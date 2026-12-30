# Institutional data migration runbook

**Scope:** 2025 Fall, 2026 Spring, 2026 Fall and 2027 Spring; staff accounts;
housing; immigration; existing timetable; dependent academic data.
**Prerequisites:** a fresh, demo-free installation
(`docs/fresh-install-initialization-runbook.md`) and a verified backup.
**Read first:** `docs/institutional-data-migration-audit.md` (capability and
blockers) and `docs/data-migration.md` (importer contract).

This runbook does not describe a tool that does not exist. It uses the
importers and endpoints that are in the code today. Where the work is manual,
it says so.

---

## 0. Rules that do not change

1. **One cohort at a time.** Finish a cohort through reconciliation before the
   next cohort starts.
2. **Preview before apply, always.** A preview writes nothing. Never apply a
   file that was not previewed.
3. **No guessing.** A missing period, program, room, bed, student or teacher is
   an error, not a default value.
4. **No real passport or immigration document** until the institution gives
   written approval. Until then use synthetic files.
5. **Source of truth is the signed extract.** Not V1, not a screenshot, not a
   colleague's spreadsheet.
6. **Record every batch.** Keep the file, its SHA-256, the preview report, the
   apply report and the operator name in the migration log.
7. **No database edits to fix an import.** Correct the source file and re-run,
   or use the audited application action.

---

## 1. Preparation (before any import)

### 1.1 Appoint roles

| Role | Person | Responsibility |
|---|---|---|
| Migration owner | | signs each gate |
| Data owner (registrar) | | owns student/academic extract |
| Immigration officer | | owns passport/visa values and documents |
| Housing officer | | owns room inventory and assignments |
| System administrator | | runs the stack, backups, accounts |
| Observer / auditor | | checks counts independently |

### 1.2 Freeze and checksum the source

For each source file:

```bash
shasum -a 256 <file> | tee migration-log/<cohort>-<channel>.sha256
```

Store the original read-only. Work on a copy. Record the export date, the
person who exported it, and the row count.

### 1.3 Take a backup and prove it

```bash
make backup
make restore-verify
```

Record the result. Do this before every cohort and before activation delivery.

### 1.4 Create the migration log

One row per step, kept outside the application (a controlled spreadsheet is
acceptable):

`run id | date | cohort | stage | channel | file | sha256 | total | accepted | imported | skipped | rejected | operator | gate sign-off`

---

## 2. Stage 1 — Academic periods

Create the four intakes with the approved dates.

```http
POST /api/v1/academics/intakes/plan
{
  "intakes": [
    {"code": "2025-FALL", "name": "...", "start_date": "2025-09-01",
     "end_date": "2026-01-15", "status": "ACTIVE", "offerings": []},
    {"code": "2026-SPRING", ...},
    {"code": "2026-FALL", ...},
    {"code": "2027-SPRING", ..., "status": "PLANNED"}
  ]
}
```

Expected results per intake: `CREATED` or `EXISTING`. `CONFLICT` means an
existing period has other dates: **stop**, do not rewrite it. A future period
returned as `FUTURE_INTAKE_CANNOT_BE_ACTIVE` must be planned, not activated.

Check:

```http
GET /api/v1/academics/intakes/summary
```

Gate 1: four periods, dates match the signed academic calendar, 2027 Spring is
`PLANNED`.

---

## 3. Stage 2 — Programs and offerings

1. Create or confirm majors, then programs (codes are institutional).
2. For each intake, create one program offering per program that will admit
   students, or apply the timetable import with the approved program map.
3. Where a source program has no official institutional code, record the
   internal mapping in the offering description — as the timetable report
   already does — and get it signed. Do not present it as an official code.

Gate 2: every offering used later has a period and a program (or a signed
mapping note). Count offerings per intake and record it.

---

## 4. Stage 3 — Rooms, sections and the existing timetable

### 4.1 Rooms

Create classrooms for every room named in the timetable source. A room that
does not exist makes every slot in it unresolved.

### 4.2 Timetable source apply

```bash
# 1. Stage (writes no academic rows)
docker compose ... exec api python -m app.cli academic-import prepare

# 2. Read the staged batch
#    GET /api/v1/academics/imports  -> find batch id
#    GET /api/v1/academics/imports/{batch_id}

# 3. Apply with explicit maps
docker compose ... exec api python -m app.cli academic-import apply \
  --batch <uuid> \
  --period 2026-autumn=2026-FALL \
  --program business-2026a=BBA
```

The HTTP equivalents are `POST /api/v1/academics/imports/preview` and
`POST /api/v1/academics/imports/{batch_id}/apply`.

Rules:

- A source semester with no approved period map stays `HELD`. Do not invent a
  period to make it apply.
- The N103 conflict sections stay held until the institution resolves them.
- One applied batch per source checksum; roll back before applying a new
  version of the same source.

### 4.3 Reconcile

```http
GET /api/v1/academics/timetable/reconciliation?period_code=2026-FALL
```

Read, in this order: orphan sections, sections in the wrong period, orphan
entries, duplicates, invalid intervals, room double-bookings, teacher
double-bookings, sections without a teacher, cross-intake enrollments.

Repair through the normal audited endpoints, one row at a time. The report
never repairs anything.

Known state to accept in writing, not to fix by inference:

- 2025 Autumn and 2026 Spring source periods are held (dates not approved);
- 2027 Spring has no timetable in the source — structure only;
- not every slot has a section-level teacher assignment.

Gate 3: reconciliation findings are zero or listed with an owner and a decision.

---

## 5. Stage 4 — Staff and teacher accounts

Create one account per person through `POST /api/v1/users/`:

```json
{
  "email": "...", "full_name": "...", "roles": ["TEACHER"],
  "staff_id": "STF-...", "department": "...", "title": "...",
  "must_change_password": true
}
```

- The temporary password is returned once. Hand it over in person or through
  the approved channel; never by email or chat.
- Teacher assignments need the staff record, so create accounts before
  assigning teaching.
- Do not reuse a shared mailbox for more than one person.

Then assign teachers to sections (`POST /api/v1/academics/classes/{id}/teachers`).

Gate 4: every teacher in the timetable has an account and a staff record; every
management function has an owner; no role was granted "just in case".

---

## 6. Stage 5 — Student records, cohort by cohort

### 6.1 Prepare the file

Use the template:

```http
GET /api/v1/students/import/template
```

Required: `student_id`, `first_name`, `last_name`, `email`. Optional: preferred
name, date of birth (`YYYY-MM-DD`), gender, nationality, phone, emergency
contacts.

Do not include placement columns. They are refused by design.

Split at 500 rows / 5 MB. A larger cohort is several audited batches.

### 6.2 Preview

```http
POST /api/v1/students/import?dry_run=true
```

Read every row. `ERROR` must be corrected in the source. `MATCHED` is expected
on a re-run. `SKIPPED` must have a reason recorded.

### 6.3 Apply

```http
POST /api/v1/students/import
```

Default behaviour: one invalid row refuses the whole file. Do **not** use
`skip_invalid=true` for an institutional migration; fix the file instead.

### 6.4 Check

- report `total` equals the source row count;
- `failed` = 0;
- `created` equals the number of new students;
- no password or token appears in the report;
- a second preview of the same file shows zero `VALID` and the same rows
  `MATCHED`.

Gate 5: counts reconcile, zero failures, second run creates nothing.

---

## 7. Stage 6 — Admissions and placements

This stage is manual today unless the admission write flag is enabled for the
migration window and the operator uses the admission console.

For each student:

1. Create the admission in the correct period and program.
2. Verify the identity evidence (the existing verification workflow).
3. Place the student into the intake's program offering.

Rules enforced by the code:

- a future admission cannot be placed early;
- placement into an earlier intake needs the existing authorization;
- a student cannot hold two open placements;
- nothing deletes prior placement history.

Gate 6: every student in scope has one live admission and one open placement;
no placement points outside its period; the per-intake summary (`GET
/api/v1/academics/intakes/summary`) counts match the register.

---

## 8. Stage 7 — Housing

### 8.1 Structure first

Create building → floor → room → bed for the real inventory. The import cannot
create structure. Names must match the housing sheet exactly, including
spacing; otherwise every row is an unresolved reference.

### 8.2 Assignments

```http
POST /api/v1/housing/import/preview
POST /api/v1/housing/import/apply
  source_reference: "Housing sheet <cohort> <date>"
```

Columns: `student_id`, `building`, `floor`, `room`, `bed`, `start_date`
(`YYYY-MM-DD`), optional `end_date`, `notes`.

Expected: unresolved references = 0; already-housed students and occupied beds
are `SKIPPED`, never transferred. A student who must move is handled through the
transfer workflow, which records the decision.

Gate 7: every assignment resolves to a bed; no bed has two active assignments;
occupancy equals the housing sheet; a second run adds nothing.

---

## 9. Stage 8 — Immigration values

The importer takes a JSON batch, not a spreadsheet. Convert the immigration
sheet into records keyed by student number:

```json
{
  "records": [
    {"student_number": "STU-...", "passport_number": "...", "passport_country": "...",
     "passport_expiry": "YYYY-MM-DD", "visa_type": "...", "visa_expiry": "YYYY-MM-DD",
     "residence_permit_number": "...", "residence_permit_expiry": "YYYY-MM-DD"}
  ]
}
```

1. `POST /api/v1/immigration/import/preview`
2. Resolve every conflict with the immigration officer. Do not overwrite an
   existing recorded value to match the sheet; the sheet may be wrong.
3. `POST /api/v1/immigration/import/apply` with `confirm: true` and a
   `source_reference`.

All imported values are `UNVERIFIED`. Verification is a separate act, person by
person, by an authorized administrator.

Gate 8: every in-scope student has a profile or is on the missing list with a
reason; conflicts reviewed and signed; all imported values unverified; expiry
alerts match the expected list.

---

## 10. Stage 9 — Documents

Until written approval exists, use **synthetic** files only. Do not upload a real
passport image, visa sticker or immigration decision letter.

For each file:

```http
POST /api/v1/documents
  file=<binary>
  document_type=<type>
  title=<title>
  student_id=<student uuid>
  student_visible=true|false
```

- The scanner must return `CLEAN`; `503` means the scanner is down and the file
  was not stored.
- The link is made at upload. A file uploaded without `student_id` is not
  attached to a student.
- Keep an external manifest: source path, student number, document type,
  checksum, document id, scan status, uploader, time.

Gate 9: file count = row count = manifest count; all `CLEAN`; a hand-checked
sample of 20 points at the correct student and type.

---

## 11. Stage 10 — Attendance, examinations, grades

These have no importer and are entered per record.

- **Commencement:** read `GET /api/v1/attendance/commencements?status=MISSING`,
  classify each episode, approve individually. There is no bulk backfill by
  design. Corrections supersede, they do not overwrite.
- **Absences:** recorded per student, with cancellation where needed.
- **Examinations and results:** create the examination, enter results, publish.
  Publication is the point at which students see them.

**Historical-result rule:** a result is refused when the student's admission is
`COMPLETED`, `WITHDRAWN` or `CANCELLED`. Load historical results before those
admissions are closed, or get an approved rule change. Do this per intake and
record the order. See `docs/examination-results-migration-capability.md`.

Gate 10: no student has an absence before a commencement; the `MISSING` queue is
empty or explained; no result is published before verification; every historical
result belongs to a student whose admission was live at load time.

---

## 12. Stage 11 — Activation delivery

Imported students have accounts that cannot sign in. They hold a single-use
activation token (hash only in the database).

1. Confirm the mailbox for each student. Missing contact blocks activation.
2. Issue the activation through `POST /api/v1/users/{user_id}/activation` with
   the identity check recorded and a reference.
3. Deliver the link out of band (staff-issued link). `ACTIVATION_RETURN_LINK`
   must stay false in production.
4. Track delivery in the migration log: issued, delivered, completed.
5. Re-read `GET /api/v1/users/migration/account-report` for awaiting, missing
   contact, ambiguous and admin-intervention counts.

Do this **after** placements and housing, so a broken record does not produce a
usable account.

Gate 11: issued = delivered + documented exceptions; no raw token stored or
sent by the system; every completion is audited.

---

## 13. Stage 12 — Final reconciliation and acceptance

Run in this order:

1. `GET /api/v1/academics/intakes/summary` — per intake: students, housed,
   immigration profiles, timetable status, blocking findings.
2. `GET /api/v1/academics/timetable/reconciliation?period_code=…` per intake.
3. `GET /api/v1/users/migration/account-report`.
4. Student CSV export and count comparison against the source register.
5. Immigration CSV export and count comparison.
6. Housing occupancy against the housing sheet.
7. Document manifest against stored files.

Then complete the acceptance checklist in
`docs/institutional-data-migration-audit.md` §10. Every line needs an artefact,
not an assurance.

---

## 14. When something goes wrong

| Situation | Do this | Do not do this |
|---|---|---|
| Student import aborted on one bad row | fix the row, re-run; nothing was written | use `skip_invalid` to get past it |
| Housing room not found | create the room through the structure endpoint, then re-preview | rename the source row to match a different room |
| Immigration conflict | investigate with the officer; keep the recorded value if it is right | overwrite to make the batch pass |
| Timetable batch wrong | `academic-import rollback --batch <id>`, fix the map, re-apply | delete sections by hand |
| Wrong student created | archive, disable the account, import the corrected row | delete rows from the database |
| Activation link lost | revoke and reissue (`DELETE` then `POST` activation) | try to recover the token; only the hash exists |
| Scanner down | restore ClamAV, retry uploads | set `MALWARE_SCANNER=disabled` to continue |
| Demo data found | stop; identify the source database; rebuild from an empty one | delete individual rows and continue |

Rollback limits, stated plainly: students can be archived but not deleted;
housing assignments can be ended but keep history; immigration values can be
corrected but an import cannot be "un-run"; documents already stored are not
reversible; delivered activation links can only be revoked and reissued.

---

## 15. Stop conditions

Stop the migration and escalate if:

- the source extract is not signed or its counts differ from the register;
- any import reports `ERROR` rows that cannot be resolved;
- an existing period's dates conflict with the approved calendar;
- a student appears in two cohorts, or two student numbers share one person's
  records;
- a real passport/immigration document is about to be uploaded without written
  approval;
- demo identities are present in the institutional database;
- the backup cannot be restored.
