# Institutional data migration readiness audit

**Date:** 2026-12-09
**Scope:** how SYCUMAIN V3 is populated with real university data before the small-server pilot.
**Status:** audit and plan only. Nothing was imported, no schema was changed, no importer was written.

Evidence tags used below:

- **[V]** — read in the code in this repository and confirmed in this audit.
- **[E]** — shown by a test or report that already ran in this repository (not re-run here).
- **[U]** — not verified in this audit; must be proved before it is depended on.

The companion documents are
`docs/fresh-install-initialization-runbook.md`,
`docs/institutional-data-migration-runbook.md`,
`docs/examination-results-migration-capability.md` and
`docs/future-intake-lifecycle-capability.md`. The proposed changes are in
`docs/v3-gap-closure-implementation-plan.md`.

---

## 1. Method

The audit read the actual implementation, not the plans:

- importers: `app/services/student_import.py`, `housing_import.py`,
  `immigration.py`, `academic_import.py`;
- routers: `student_import.py`, `housing.py`, `immigration.py`,
  `academic.py`, `users.py`, `documents.py`;
- startup and seed path: `app/main.py`, `app/seed*.py`, `app/cli.py`,
  `app/config/settings.py`;
- operational surface: `Makefile`, `docker-compose.prod.yml`,
  `scripts/preflight-prod.sh`, `scripts/provision-db-roles.sh`;
- existing claims: `docs/data-migration.md`, `docs/migration-rehearsal-report.md`,
  `docs/scu-timetable-reconciliation-report.md`,
  `docs/attendance-commencement-backfill.md`,
  `docs/production-readiness-certification-v3.md`.

Where a document and the code disagreed, the code wins and the difference is
recorded in §9.

---

## 2. Verified import capability

Three channels take a file or batch from an operator. One channel imports the
timetable source. Everything else is created through application endpoints.

### 2.1 Students — CSV

| Property | Result | Evidence |
|---|---|---|
| Entity | Student record + user account + activation token | `student_import.py` **[V]** |
| Endpoint | `POST /api/v1/students/import` (multipart), `?dry_run=true`, `?skip_invalid=true` | `routers/student_import.py` **[V]** |
| Dry run | Yes. `dry_run` validates and reports; writes nothing | **[V]** |
| Validation | Required columns, header aliases, UTF-8, delimiter sniff, ISO dates only, gender enum, email format | **[V]** |
| Duplicate detection | Student number and email, in file and in database; identity mismatch and ambiguous identity are separate codes | **[V]** |
| Atomicity | Whole file in one transaction; one invalid row refuses the batch unless `skip_invalid` is set | **[V]** |
| Error reporting | Per-row `VALID / CREATED / MATCHED / SKIPPED / ERROR` with code and message | **[V]** |
| Repeatable | Yes. A second run matches existing students and creates no duplicate | **[E]** `tests/test_student_import.py`, `tests/test_migration_rehearsal.py` |
| Audit | `student.imported` with counts, actor, source request | **[V]** |
| Limits | 500 rows and 5 MB per file (`MAX_IMPORT_ROWS`, `MAX_IMPORT_SIZE_MB`) | **[V]** |
| Placement columns | Refused, not ignored (`IMPORT_PLACEMENT_COLUMNS_RETIRED`) | **[V]** |
| Import history / undo | No batch table. Audit log only. No delete; archive exists | **[V]** |
| UI | `components/students/import-students-dialog.tsx` | **[V]** |

### 2.2 Housing assignments — CSV

| Property | Result | Evidence |
|---|---|---|
| Entity | `housing_assignments` only; never buildings, rooms or beds | `housing_import.py` **[V]** |
| Endpoint | `POST /housing/import/preview`, then `POST /housing/import/apply` with `source_reference` | `routers/housing.py` **[V]** |
| Dry run | Yes, the preview is a real validation pass | **[V]** |
| Validation | Student exists, ISO dates, end ≥ start, building/floor/room/bed resolve, room in service | **[V]** |
| Duplicate detection | Duplicate student or bed inside the file, already-housed student, occupied bed | **[V]** |
| Atomicity | One transaction for all assignments; an integrity conflict rolls the batch back | **[V]** |
| Error reporting | Per-row `VALID / CREATED / SKIPPED / ERROR` with codes such as `STUDENT_NOT_FOUND`, `IMPORT_UNRESOLVED_REFERENCE`, `BED_OCCUPIED` | **[V]** |
| Repeatable | Yes; a second run reports the same rows as skipped | **[E]** `tests/test_housing_import.py`, `tests/test_import_interop.py` |
| Audit | `housing.import.applied` with source reference | **[V]** |
| Import history / undo | No batch table. Undo is per assignment: end or transfer, history kept | **[V]** |
| UI | `components/housing/import-housing-dialog.tsx` | **[V]** |

### 2.3 Immigration values — JSON batch, not a file

| Property | Result | Evidence |
|---|---|---|
| Entity | Immigration profile fields, keyed by student number (record id accepted) | `services/immigration.py` **[V]** |
| Endpoint | `POST /immigration/import/preview`, `POST /immigration/import/apply` with `confirm: true` | `routers/immigration.py` **[V]** |
| Input format | JSON array. No CSV or XLSX parsing and no upload field | **[V]** |
| Dry run | Yes, preview writes nothing | **[V]** |
| Validation | Per-record checks; conflicts when an existing value differs | **[V]** |
| Duplicate detection | Two records for one student in a batch is a rejected input | **[V]** |
| Atomicity | One commit for the applied records; conflicts are skipped and reported, not rolled back | **[V]** |
| Trust state | Always `UNVERIFIED`; version row per change | **[V]** |
| Repeatable | Yes; identical values are reported unchanged | **[E]** `tests/test_immigration_cohort.py` |
| Audit | `immigration.import.applied` without record contents | **[V]** |
| Import history / undo | Version history per profile; no batch undo | **[V]** |
| UI | `components/immigration/import-dialog.tsx` (JSON paste/upload of a normalized batch) | **[V]** |

### 2.4 Timetable source — JSON, staged

| Property | Result | Evidence |
|---|---|---|
| Source | `docs/scu-timetable-reference.json` (3 semesters, 15 offerings, 52 sessions, 11 rooms) | `academic_import.py` **[V]** |
| CLI | `python -m app.cli academic-import prepare \| apply --batch … --period SRC=PERIOD --program SRC=PROGRAM \| rollback` | `app/cli.py` **[V]** |
| HTTP | `POST /academics/imports/preview`, `…/{batch}/apply`, `…/{batch}/rollback`, `GET /academics/imports` | `routers/academic.py` **[V]** |
| Dry run | `prepare` stages every object in `academic_import_batches/rows` and writes no academic row | **[V]** |
| Mapping | A source semester must be mapped to an existing dated period; an unmapped row is `HELD`, never guessed | **[V]** |
| Duplicate protection | One APPLIED batch per source SHA-256 | **[V]** |
| Atomicity | Apply runs in one transaction with the timetable write lock | **[V]** |
| Rollback | Deletes rows owned by that batch, by target id | **[V]** |
| Provenance | Batch + row table is the history; `docs/scu-timetable-reconciliation-diff.json` records the diff | **[V]** / **[E]** |
| Reconciliation | `GET /academics/timetable/reconciliation?period_code=…` — read-only findings | `timetable_reconciliation.py` **[V]** |

### 2.5 Everything else — endpoint by endpoint, no file import

These modules have working create/update endpoints and no bulk loader:
majors, programs, courses, periods, program offerings, classrooms, class
sections, teacher assignments, enrollments, admissions, placements, housing
structure (building → floor → room → bed), staff/teacher accounts, role
assignment, calendar (vacations, holidays), examinations and results, absence
records, announcements, support tickets, documents.

Separately governed workflows:

- **Admissions** are written through the admission lifecycle, behind
  `ADMISSIONS_WRITE_ENABLED` (default **false**). **[V]** `settings.py`
- **Placements** are written through `services/placement.py`, with intake and
  program rules and an audit entry. **[V]**
- **Attendance commencements** are approved per student. There is no automatic
  backfill by design. **[V]** `docs/attendance-commencement-backfill.md`
- **Documents** are uploaded one file at a time, scanned before storage, and
  linked to a student by `student_id` at upload. **[V]** `routers/documents.py`,
  `services/malware_scan.py`

### 2.6 Export capability

| Export | Format | Evidence |
|---|---|---|
| Student directory | CSV, `GET /students/export`, ADMIN/MANAGEMENT, cap 10,000, audited | **[V]** |
| Immigration overview | CSV, `GET /immigration/overview/export`, filtered, cap `MAX_EXPORT_ROWS` | **[V]** |
| Housing, timetable, admissions, exams, attendance | No export endpoint found | **[V]** |
| Reports module | Read-only aggregates, no CSV download | **[V]** `routers/reports.py` |

---

## 3. Complete data inventory

"Source format" is what the institution is expected to hold today. "Status" says
what the code can do now.

### 3.1 Identity and access

| Data | Source | Method | Status | Reference data needed | Depends on | Validation / reconciliation | Attachments | History / rollback |
|---|---|---|---|---|---|---|---|---|
| Roles, permissions | code policy | seeded at every startup | Working **[V]** | none | — | exact set reconciled each start | no | n/a |
| First administrator | operator | `python -m app.cli bootstrap-admin` | Working **[V]** | none | database migrated | refuses if an admin exists without `--force`; temp password, forced change | no | account deactivation |
| Staff / teacher accounts | HR list (spreadsheet) | `POST /users/` one by one, with `staff_id`, `department`, `title` | Works, no bulk path **[V]** | role TEACHER/MANAGEMENT/ADMIN | permissions seeded | email uniqueness, role-assignment rules, temp password shown once | no | deactivate; no delete |
| Student accounts | student CSV | created by the student importer | Working **[V]** | role STUDENT | student row | no password; activation token hashed; `ACCOUNT_NOT_ACTIVATED` gate | no | disable; revoke/reissue activation |

### 3.2 Academic reference and delivery

| Data | Source | Method | Status | Reference data needed | Depends on | Validation / reconciliation | Attachments | History / rollback |
|---|---|---|---|---|---|---|---|---|
| Timetable formats and slots | code / migration | alembic reference migration `a7b8c9d0e1f2` | Working **[V]** | none | schema | fixed labels | no | migration only |
| Majors | institutional list | `POST /academics/majors` | Works, manual **[V]** | none | — | code uniqueness | no | none (no delete) |
| Programs | institutional list | `POST /academics/programs` | Works, manual **[V]** | major | major | code uniqueness | no | none |
| Courses | catalogue | `POST /academics/courses`, or timetable import (name only) | Manual; import creates name/source key only, no credits **[V]** | program where applicable | — | duplicate code/name | no | academic import rollback |
| Periods / intakes | registrar dates | `POST /academics/periods`, `POST /academics/intakes/plan` | Working **[V]** | none | — | ISO dates, end ≥ start, future intake cannot be ACTIVE, existing period with other dates is `CONFLICT` | no | additive; date correction is a separate audited flow |
| Program offerings | registrar | `POST` offering, or timetable import with explicit map | Working **[V]** | period, program | period, program | selectable flag, mapping required | no | academic import rollback |
| Classrooms / rooms | facilities list | `POST /academics/classrooms` | Working, manual **[V]** | none | — | room code uniqueness | no | none |
| Class sections | timetable / registrar | `POST` section, timetable import, section-offering links | Working **[V]** | course, period, offering | course, period | section code, capacity, period scope | no | academic import rollback |
| Teacher assignments | teaching plan | `POST` teacher assignment per section | Works, manual **[V]** | staff record | section, staff | same-period rule | no | unassign |
| Enrollments | registrar | `POST /classes/{id}/enrollments` one by one | Works, no bulk **[V]** | section, placement | placement, section | placement/intake authorization, capacity, duplicates | no | drop enrollment (status kept) |
| Timetable entries | source JSON | `academic-import` staged apply | Working for 2026 Autumn; 2025 Autumn and 2026 Spring held; 2027 absent **[E]** | periods mapped, programs mapped, rooms | sections, offerings | conflict report: double bookings, orphan sections, cross-intake enrollment | no | batch rollback |

### 3.3 Students, admission, housing, immigration

| Data | Source | Method | Status | Reference data needed | Depends on | Validation / reconciliation | Attachments | History / rollback |
|---|---|---|---|---|---|---|---|---|
| Student core records | intake spreadsheet | CSV import | Working **[V]/[E]** | role STUDENT | — | identity rules, ISO dates, refusal on any bad row | no | archive only |
| Admissions | admissions register | admission lifecycle API (flag **off** by default) | Implemented, gated **[V]** | period, offering | student, period | admission state machine, verification queue | no | status history; no delete |
| Placements | registrar decision | `services/placement.py` API | Working **[V]** | offering | admission, student | intake rules, earlier-intake authorization, future admission rule | no | placement end (history kept) |
| Housing structure | facilities plan | building/floor/room/bed endpoints | Works, manual **[V]** | none | — | uniqueness, active flags | no | deactivate |
| Housing assignments | housing spreadsheet | CSV preview/apply | Working **[V]/[E]** | resolved structure | student, bed | bed resolution, occupancy, no transfer on import | no | end / transfer; source reference kept |
| Immigration profiles | immigration office sheet | JSON batch preview/apply | Working, JSON only **[V]** | student | student | blank-fill only, conflicts reported, always UNVERIFIED | passport scans separate | version history; no batch undo |

### 3.4 Operations

| Data | Source | Method | Status | Reference data needed | Depends on | Validation / reconciliation | Attachments | History / rollback |
|---|---|---|---|---|---|---|---|---|
| Documents | scanned files | `POST /documents` one file per call | Working; scanner required **[V]** | document type list | student (optional), storage, ClamAV | size/type validation, fail-closed scan | **yes, the file itself** | status/archive; bytes not versioned |
| Attendance commencement | admission history | per-student approval | Working, no backfill **[V]** | admission episode | placement, calendar | queue `MISSING`/`RECORDED`, corrections supersede | no | supersession history |
| Absences | class records | API per record | Working, no import **[V]** | sections, calendar | enrollment, commencement | overlap/duplicate checks | no | cancellation rows |
| Examinations and results | exam office | API and full staff UI, per exam and per result | Working, no bulk **[V]/[E]** | sections, period | enrollment, placement, live admission | publication gate, one live result per student, score ceiling, time and room clashes | no | correction supersedes; cancellation keeps the record |
| Calendar (vacations, holidays) | academic calendar | API | Working, no import **[V]** | none | period | date ranges | no | additive |
| Announcements | communications | API, or demo seed only in dev | Working, no import **[V]** | none | — | locale translations | no | status/expiry |
| Support tickets | students | in-app | Not migration data **[V]** | — | student | — | maybe | none |
| Notifications | system | generated | Not migration data **[V]** | — | events | — | no | expiry |
| Audit log | system | written by every action | Working, immutable **[V]** | — | — | append-only | no | no delete |

---

## 4. Dependency and import-order diagram

```
 (0) Install
      |
      v
 (1) Schema: alembic upgrade head
      |
      v
 (2) Roles + permissions (startup, unconditional)
      |
      v
 (3) First administrator (bootstrap-admin)
      |
      +--> (4) Staff / teacher / management accounts (one by one)
      |
      v
 (5) Academic reference: majors -> programs -> courses
      |
      v
 (6) Periods / intakes  (2025 Fall, 2026 Spring, 2026 Fall, 2027 Spring)
      |
      v
 (7) Program offerings per intake
      |
      +--> (8) Classrooms (rooms)
      |          |
      |          v
      |     (9) Class sections -> section-offering links -> timetable entries
      |          |
      |          v
      |    (10) Teacher assignments
      |
      v
(11) Students (CSV)  ------------------+
      |                               |
      v                               |
(12) Admissions                       |
      |                               |
      v                               |
(13) Placements (intake + program)    |
      |                               |
      +--> (14) Enrollments           |
      +--> (15) Housing assignments --+
      +--> (16) Immigration values ---+
      +--> (17) Documents (per file) -+
      +--> (18) Attendance commencement -> absences
      +--> (19) Examinations and results
      |
      v
(20) Activation links, issued and delivered out of band
      |
      v
(21) Reconciliation: intake summary, timetable report, account report
```

Rules taken from the code, not invented here:

- A student row cannot carry placement; placement is a separate act. **[V]**
- A placement needs an offering in the right period. **[V]**
- Housing import needs student and bed to exist first. **[V]**
- Immigration import needs the student number to exist. **[V]**
- Timetable apply needs the period and program maps approved first. **[V]**
- Activation is issued at student creation, but delivery is an explicit,
  audited act; nothing is delivered by the importer. **[V]**

---

## 5. Fresh installation: what is empty, what is seeded

Full procedure: `docs/fresh-install-initialization-runbook.md`.

| Item | Fresh production state | How it becomes real |
|---|---|---|
| Schema | empty database; `alembic upgrade head` through `make prod-migrate` | explicit step, never on container start **[V]** |
| DB roles | `make prod-provision` creates the constrained app role | operator step **[V]** |
| Roles, permissions | seeded on every API start | automatic **[V]** |
| Administrator | none | `bootstrap-admin` **[V]** |
| Demo accounts (admin@, student@, STU-101 cohort) | **not created**. Production validator refuses `SEED_DEMO_DATA=true`; default in production is false | must never be enabled **[V]** |
| Timetable formats and slots | created by the reference migration | automatic with schema **[V]** |
| Academic periods, programs, offerings, courses, sections, rooms | **empty** | explicit API calls / timetable import **[V]** |
| Students, staff, housing, immigration, documents | **empty** | imports and workflows **[V]** |
| Document storage root | created on first use (`STORAGE_LOCAL_ROOT`, default `var/storage`) | automatic; must be a persistent volume in production **[V]** |
| ClamAV | service in `docker-compose.prod.yml`; API waits for it; uploads are refused when it is down | automatic, but signature download needs network **[V]** |
| Audit log | empty, append-only | written by actions **[V]** |

Demo-data safety, stated precisely:

1. `should_seed_demo_data` is false when `ENVIRONMENT=production`, whatever
   `SEED_DEMO_DATA` says. It is also false in `testing`. **[V]**
2. The production settings validator **adds a problem** when
   `SEED_DEMO_DATA` is true, so startup validation fails. **[V]**
3. Demo rows carry the `[DEMO]` marker (announcements) and fixed identities
   (`STU-001`, `STU-101…`). They are not cleaned up automatically if a
   development database is copied to production. That copy is forbidden by
   the runbook, but the system does not detect it. **[V]**

---

## 6. Institutional migration sequence (agreed scope)

Cohorts: 2025 Fall, 2026 Spring, 2026 Fall, 2027 Spring.
Detailed procedure: `docs/institutional-data-migration-runbook.md`.

| Stage | Content | Gate before the next stage |
|---|---|---|
| 0 | Freeze V1 extracts; checksums; named data owner | extract signed off |
| 1 | Periods for 4 intakes; 2027 Spring `PLANNED` | `intakes/summary` shows 4 periods, no ACTIVE future period |
| 2 | Programs and offerings per intake | every offering has a program or an approved internal mapping note |
| 3 | Rooms, sections, timetable source apply per period | reconciliation report has no unexplained orphan section |
| 4 | Staff and teacher accounts | each teacher has a staff record and the intended role |
| 5 | Students, cohort by cohort (≤500 rows per file) | zero `ERROR` rows; counts match source |
| 6 | Admissions and placements per cohort | every student has one open placement in the right intake |
| 7 | Housing structure, then assignments | no unresolved reference; occupancy matches housing sheet |
| 8 | Immigration values (JSON), always unverified | conflict list reviewed and signed |
| 9 | Documents, per file, synthetic until approved | no real passport scan before written approval |
| 10 | Commencements, then absences/exams if in pilot scope | `MISSING` queue empty or explained |
| 11 | Activation links, out of band | delivery log matches issued count |
| 12 | Reconciliation and acceptance checklist | all acceptance items pass |

Rules that constrain the sequence (already implemented, not new):

- A future period cannot be created ACTIVE (`FUTURE_INTAKE_CANNOT_BE_ACTIVE`). **[V]**
- An existing period with other dates is `CONFLICT` and is not overwritten;
  correction needs `ACADEMIC_PERIOD_DATE_CORRECTION_ENABLED` and the
  correction permission. **[V]**
- A placement into an earlier intake needs the existing authorization rule. **[V]**
- Imported immigration values are unverified and never overwrite a differing
  recorded value. **[V]**
- Housing import never transfers a housed student. **[V]**

---

## 7. Missing capabilities and blockers

### 7.1 Genuine blockers

| # | Blocker | Evidence | Affect |
|---|---|---|---|
| B1 | **No bulk path for admissions and placements.** The only route is the admission workflow, one student at a time; and `ADMISSIONS_WRITE_ENABLED` is false by default. | **[V]** `settings.py`, `services/admission.py` | ~2,000+ placements cannot be done at a desk in the pilot window |
| B2 | **No approved source extract.** No real cohort data has been supplied or signed off. V1's own applied import batch disagrees with its effect (3 periods / 33 sections claimed, 1 / 9 applied). | **[E]** `docs/production-readiness-certification-v3.md` § | every stage depends on it |
| B3 | **Immigration intake is JSON only.** A registrar holds a spreadsheet of passport data; no CSV/XLSX parsing and no per-row file report. | **[V]** `routers/immigration.py` | manual JSON conversion, error-prone, no 500-row cap semantics |
| B4 | **No bulk document intake.** One upload per file; no way to attach a directory of scans to student numbers. | **[V]** `routers/documents.py` | thousands of passport/visa scans cannot be loaded in pilot time |
| B5 | **No coordinated migration runner / batch ledger across channels.** Student, housing and immigration imports have no batch table and no cross-channel order. Only the academic import has one. | **[V]** | partial migrations are hard to resume and to prove |
| B6 | **Timetable source is incomplete for the agreed scope.** No 2027 Spring data; 2025 Autumn and 2026 Spring held; no section-level teacher for every slot. | **[E]** `docs/scu-timetable-reconciliation-report.md` | 3 of 4 intakes are structure-only |
| B7 | **No approval evidence for real personal data.** The pilot must use synthetic passport/immigration documents until the institution approves real ones in writing. | **[V]** policy in `docs/data-migration.md`; no approval record exists | stage 9 cannot use real scans |

### 7.2 Not blockers, but needed for a clean migration (ordered)

| # | Improvement | Why |
|---|---|---|
| I1 | XLSX read for students, housing and immigration | the office holds `.xlsx`, not CSV/JSON |
| I2 | Batch table for student / housing / immigration imports, with counts, source checksum and status | resume, prove and report a migration |
| I3 | Import-history screen (the data exists in the audit log) | operator can see what was applied, by whom |
| I4 | Bulk account creation for staff (CSV of name, email, staff id, role) | staff accounts are currently one by one |
| I5 | CSV export for housing, admissions, placements and timetable | reconciliation against source files |
| I6 | Bulk document intake keyed by student number + document type | the expensive manual step |
| I7 | A dry-run summary across channels (students, placements, housing, immigration) | one number the institution can sign |
| I8 | Explicit "environment is institutional" banner/assertion, plus a check that refuses known demo identities (`STU-001`, `STU-101…`, `[DEMO]`) on a production database | demo data must not enter silently |

### 7.3 Is a controlled migration runner needed?

**Yes — as an orchestrator, not a second importer.**

Reasons, grounded in the code:

- The per-entity guarantees already exist and are tested. Re-implementing them
  would duplicate validation rules and create two truths. **[V]**
- What is missing is *order, resume and proof*: which cohort, which file,
  which checksum, which stage, what was skipped and why. Today that lives in a
  human's notebook plus the audit log. **[V]**
- The academic importer already shows the correct shape: a batch row, staged
  rows, target ids, an APPLIED status, and a rollback that removes only what
  the batch created. **[V]**
- A runner can call the existing services in one process, or the existing HTTP
  endpoints with a service account. It must not parse CSVs itself.

Minimum runner scope for the pilot:

1. A `migration_run` table: run id, cohort, stage, source file name, SHA-256,
   actor, started/finished, status.
2. A `migration_run_step` table: channel, input checksum, counts
   (total/accepted/imported/skipped/rejected), outcome, error summary.
3. A `--dry-run` for the whole run that calls each importer in preview mode.
4. Resume by (run, step): a step that already succeeded with the same input
   checksum is reported, not re-executed.
5. No new validation rules. It calls `import_students`, housing preview/apply,
   immigration preview/apply, and the placement/admission services.
6. A stop gate: it refuses to start if the target database is production and
   the run is not marked approved, and it refuses known demo identities.

Estimate: schema + service + CLI + tests. It touches no existing importer
logic. That is the smallest change that turns "a set of importers" into "a
migration the institution can accept".

**Not needed:** a document importer rewrite, a second timetable importer, an
ETL platform, or a staging database (a rehearsal database is enough).

---

## 8. Small-server pilot data readiness

The pilot must load only what the pilot screens need. Real passport and
immigration documents are **not** approved.

### 8.1 Must be loaded before the pilot starts

| Item | Minimum | Reason |
|---|---|---|
| Administrator | 1 | bootstrap |
| Staff accounts | 3–5: 1 management, 1 admissions, 1 housing, 1–2 teachers | every workflow needs an owner and an approver |
| Periods | the 4 agreed intakes, 2027 Spring PLANNED | screens and reports are period-scoped |
| Programs and offerings | at least the programs the pilot students use | placement needs an offering |
| Rooms and sections | the timetabled sections for the pilot cohort | timetable and attendance |
| Students | 10–20 sample records, clearly marked as pilot, full student number/email | import, activation, login |
| Placements | one per sample student | student portal and reports |
| Housing | structure for 1 building, 1 floor, 3 rooms, 6 beds; 4 assignments | housing screens |
| Immigration | synthetic values for 4–6 students, with **synthetic** document files | immigration screens and expiry alerts |
| Documents | 4–6 non-passport sample PDFs (e.g. insurance letter) | upload, scan, preview |
| Commencements | for pilot students with absences | attendance screens |
| One examination and a few results | pilot section only | grading screens |

### 8.2 May remain empty

Announcements beyond one, support tickets, notifications history, calendar
vacations beyond the current term, historical cohorts, the other three
intakes' students, and all reports that are not pilot-scoped.

### 8.3 Must be tested with sample records, not real ones

- CSV student import with a deliberately bad row (batch refused).
- Housing import with an unknown room (unresolved reference).
- Immigration apply with a conflicting value (conflict reported).
- Document upload with ClamAV down (503, file not stored).
- Activation link issue → status → complete.
- Timetable reconciliation on the pilot period.
- A second run of each import (no duplicates).

### 8.4 Pilot stop conditions

Stop and escalate if: any real passport/visa image enters pilot storage; any
import reports `ERROR` rows; demo identities appear; a period date conflicts;
or reconciliations disagree with the source counts.

---

## 9. Document / code disagreements found

| Document claim | Code reality |
|---|---|
| `docs/data-migration.md` says all three channels audit "every applied run" | True for students/housing/immigration, but only the academic import has a batch table. "Run" means one audit entry, not a retrievable batch. **[V]** |
| `docs/data-migration.md` lists `dry_run`/`skip_invalid` for students only | Correct: housing uses preview/apply, immigration uses confirm flag. **[V]** |
| Claims that 2025 Autumn and 2026 Spring timetables are "held pending dates" | Consistent with the code (`HELD` rows, `PERIOD_NOT_MAPPED`), but the source also lacks 2027 Spring and complete teacher assignment. **[V]/[E]** |
| Earlier readiness statements give no migration percentage | This audit sets one; see §11. |

No security defect was found in the import path in this audit: no credential is
returned by an import report, imported immigration is always unverified, and
uploaded bytes are scanned before storage. **[V]**

---

## 10. Measurable acceptance checklist

Each item is pass/fail with a recorded artefact. A migration is accepted only
when every item passes for every cohort in scope.

**Reference data**
- [ ] 4 periods exist with the approved ISO dates; 2027 Spring status is `PLANNED`.
- [ ] Every offering used by a placement points to the correct period and a program (or an approved internal mapping note).
- [ ] `GET /academics/intakes/summary` counts match the source counts for each intake.

**Students and accounts**
- [ ] Source row count = report `total` for every file, and the sum matches the cohort register.
- [ ] Report `failed` = 0, or each failure has a written resolution.
- [ ] Every imported student has exactly one account; no account has a usable password.
- [ ] Second run of the same file: `created` = 0, `matched` = number of existing rows.
- [ ] `GET /users/migration/account-report` counts (created, matched, awaiting activation, missing contact, ambiguous) equal the register.

**Admissions and placements**
- [ ] Every student in scope has one live admission and one open placement in the agreed intake.
- [ ] No student is placed in an earlier intake without the recorded authorization.
- [ ] No placement points to an offering of another period.

**Housing**
- [ ] Every assignment resolves to a real bed; unresolved references = 0.
- [ ] Occupied beds = assignments; no bed has two active assignments.
- [ ] Second run reports the same rows as skipped; no new assignment.
- [ ] Each batch carries its `source_reference`.

**Immigration**
- [ ] Every in-scope student has a profile; missing = 0 or listed.
- [ ] All imported values are `UNVERIFIED`; conflicts are listed and signed off.
- [ ] No import response, log or report contains a document number or passport value (spot-check logs).
- [ ] Expiry alerts generated for expired/expiring records match the expected list.

**Timetable**
- [ ] Reconciliation report has no orphan section and no cross-period timetabled entry, except items explicitly accepted in writing.
- [ ] Room and teacher double-bookings = 0 within each period.
- [ ] Every section has a teacher, or is on the accepted exception list.

**Documents**
- [ ] Every stored file has `scan_status = CLEAN` (or `LEGACY_UNSCANNED` only for pre-existing files, with a plan).
- [ ] Each file is linked to the correct student and document type; sample of 20 checked by hand.
- [ ] No file exists without a database row, and no row without a file (count both).

**Safety**
- [ ] `SEED_DEMO_DATA` is unset or false; no `STU-101…`, `admin@school.portal`, or `[DEMO]` row exists in the target database.
- [ ] Audit log contains one entry per applied import with actor and counts.
- [ ] Backup taken and restore verified before stage 5 and before stage 11.

**Pilot**
- [ ] All §8.1 items present; §8.3 tests executed with results recorded.
- [ ] No real passport or immigration document present.

---

## 11. Readiness percentages (with assumptions)

These are judgements about **migration capability**, not about the application.
Weights and scores are stated so they can be argued with.

| Area | Weight | Score | Main reason |
|---|---:|---:|---|
| Student core records | 15% | 90 | strict CSV import, tested, repeatable |
| Account provisioning and activation | 10% | 75 | works; delivery needs SMTP and an operator process |
| Admissions and placements for 4 intakes | 20% | 35 | no bulk path, write flag off by default |
| Immigration records | 10% | 55 | JSON only, unverified-by-design, no batch ledger |
| Housing structure and assignments | 10% | 60 | import solid; structure manual; no bulk load |
| Timetable source import and reconciliation | 15% | 65 | importer and report proven; source incomplete for 3 of 4 intakes |
| Staff and teacher accounts | 5% | 45 | one-by-one only; no staff CSV |
| Documents | 10% | 20 | one file per call; no association manifest |
| Attendance, exams, grades, calendar | 5% | 40 | examinations have a full tested UI and publication gate; historical results need bulk intake and a grading-rule decision; attendance and grades are API-only |

Weighted result: **≈55% ready** for an institutional migration as scoped. The
earlier figure was 54%; the examination module was scored too low because this
audit had not read it in full. See
`docs/examination-results-migration-capability.md`.

Read with these assumptions:

- The four cohorts total roughly 2,000 students. A small cohort would raise the
  admissions score, but the missing bulk path remains.
- The immigration office can produce a correct JSON batch. If it cannot, the
  score drops.
- ClamAV is reachable and the document store is persistent.
- "Ready" means the office can execute the plan with the named manual effort,
  not that the plan is automated.

Other numbers for context:

| Measure | Value | Basis |
|---|---:|---|
| Modules with a verified file/batch import | 3 of 3 operational import channels + timetable | §2 |
| Modules whose only input is a form | 12 | §3 |
| Real institutional data migrated | **0%** | no approved extract, none imported |
| Small-server pilot data readiness | **≈68%** | §8 list vs available capability; lowest items are documents and placements |
| Production safety of demo data | 100% blocked by validator | `SEED_DEMO_DATA` refused and default false in production |

Previous documents gave no migration-specific percentage; earlier statements
were qualitative ("RED / NOT VERIFIED"). The 55% figure replaces that with a
decomposed estimate and does not claim any real data has been migrated.

---

## 12. Decisions needed before implementation

1. Approve or reject the orchestrator in §7.3 (recommended: approve, narrow
   scope, no new validation rules).
2. Name the authoritative source for each cohort and the person who signs it.
3. Decide the admissions/placement bulk route: enable `ADMISSIONS_WRITE_ENABLED`
   for the migration window, or accept per-student manual entry.
4. Approve the pilot document set as synthetic only, or provide written
   approval for real scans.
5. Confirm the four intake dates and the 2027 Spring `PLANNED` status.
6. Confirm whether the pilot needs attendance, examinations and grades at all;
   if yes, examinations can be entered through the existing UI, but historical
   results need a bulk intake and a grading-rule decision. Attendance and grades
   remain API-only.
7. Decide the examination questions in
   `docs/examination-results-migration-capability.md` §7: grading rules,
   admission status during historical result loading, retakes, and whether a
   bulk result importer is approved.
8. Decide the future-intake questions in
   `docs/future-intake-lifecycle-capability.md` §7: enrollment screen, assessment
   and grade screens, and the admissions write flag.

No code will be written until these are answered.

---

## Appendix A — three-intake coverage matrix

Each cell states what the code can do for that domain, then the source status.
No cohort extract exists for any intake, so no cell can be called migrated.

| Domain | 2025 Fall | 2026 Spring | 2026 Fall | 2027 Spring (future) |
|---|---|---|---|---|
| Students and identities | CSV import ready **[V]/[E]**; source: none | CSV import ready; source: none | CSV import ready; source: none | CSV import ready; no source yet |
| Admissions | lifecycle API, flag off; one at a time **[V]**; source: none | same | same | same |
| Enrollment history | stored as `Enrollment` rows; no bulk, no UI **[V]**; source: none | same | same | same |
| Programs and periods | manual + intake plan; dates mandatory **[V]**; source: none | same | same | period can be created `PLANNED` |
| Offerings and courses | manual and timetable import **[V]**; source: none | same | same | manual; no source |
| Sections and registrations | manual, timetable import, reconciliation **[V]**; source: partial (held) | partial | applied 2026 Autumn sample **[E]** | source absent |
| Teacher assignments | manual per section; source incomplete **[V]/[E]** | source incomplete | partial | absent |
| Housing and rooms | structure manual; assignments CSV preview/apply **[V]/[E]**; source: none | same | same | not applicable yet |
| Immigration | JSON batch, always unverified **[V]**; source: none | same | same | not applicable yet |
| Documents | one file per upload, scanner required **[V]**; source: none | same | same | not applicable yet |
| Timetable | importer ready, source held **[E]** | held | applied sample **[E]** | absent |
| Examinations | full module; no bulk **[V]/[E]**; source: none | same | same | schedulable through UI |
| Results | per-result UI; publication gate **[V]/[E]**; no bulk, no grading rules; source: none | same | same | per-result UI |

Coverage rule: a row counts as covered only when the path exists **and** a
signed source file exists. On that rule, the institutional data coverage for all
three intakes is **0%**.

## Appendix B — deliverable index

| Required deliverable | Where it is |
|---|---|
| 1. Read-only readiness and capability report | this document |
| 2. Three-intake coverage matrix | Appendix A |
| 3. Examination/results migration capability | `docs/examination-results-migration-capability.md` |
| 4. Future-intake lifecycle capability | `docs/future-intake-lifecycle-capability.md` |
| 5. Existing tools and limitations inventory | §2, §3, §9 |
| 6. Source-data dependencies and reconciliation issues | §2, §4, §6, §9 |
| 7. Minimal gap-closure recommendations, by risk | §7 and §7.3; exam doc §5 |
| 8. Verification plan for checks that need a write | §8.3; exam doc §6; future-intake doc §6 |
| 9. Decisions requiring university approval | §12; exam doc §7; future-intake doc §7 |
