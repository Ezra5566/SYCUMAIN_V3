# Examination and results migration capability

**Date:** 2026-12-09
**Scope:** can V3 take the historical examination results of 2025 Fall,
2026 Spring and 2026 Fall?
**Status:** read-only assessment. No code, schema, data or configuration was
changed. No test was run.

Evidence tags: **[V]** read in the code in this audit, **[E]** covered by an
existing test that is not re-run here, **[U]** not verified.

---

## 1. What exists

The examination module is real and complete for day-to-day use. It is not a
table with no workflow behind it.

| Part | Detail | Evidence |
|---|---|---|
| Tables | `examinations`, `examination_sections`, `examination_results` | `app/models/examination.py` **[V]** |
| Migration | `alembic/versions/f3c4d5e6f7a8_examinations.py` | **[V]** |
| Service | `app/services/examination.py` (1,849 lines) | **[V]** |
| Endpoints | `/api/v1/examinations` (10 routes) | `app/routers/examination.py` **[V]** |
| Permissions | `exams.view`, `exams.manage`, `exams.record_results`, `exams.publish` | `app/permissions/constants.py` **[V]** |
| UI | Staff list/create/detail/result entry/publication; student schedule and published results | `apps/web/.../examinations/page.tsx` (1,650 lines) **[V]** |
| Tests | `apps/api/tests/test_examination.py` (1,177 lines) | **[E]** |

### 1.1 Rules the module enforces

- An examination is one event for one subject and one academic period. It can
  serve many class sections. The join table makes a duplicate event per section
  impossible. **[V]**
- Every participating section must teach the same course and belong to the same
  period. If the examination names a programme offering, every section must
  serve that offering. **[V]**
- Result eligibility comes from a live enrollment (`ENROLLED` or `COMPLETED`)
  in a participating section, plus an active student, plus a placement that
  does not contradict the section, plus a live admission episode (or no
  admission record at all). **[V]**
- One current result per student per examination is enforced by a partial unique
  index (`uq_examination_result_current`). **[V]**
- A correction supersedes the previous row. The old score, its recorder and the
  reason stay readable. **[V]**
- Results are invisible to students until `published_at` is set. The student
  payload has no score field before that. **[V]**
- A cancelled examination keeps its schedule and results, and takes no new
  results. **[V]**
- The module computes nothing: no GPA, no percentage, no pass mark, no letter
  grade, no credits. `max_score` is a ceiling typed by staff and `letter_grade`
  is a value typed by staff. **[V]**
- Room and student time clashes are refused. Timetable slots are not treated as
  room bookings. **[V]**

### 1.2 Authorization, as implemented

| Action | Admin | Management | Teacher | Student |
|---|---|---|---|---|
| View calendar | yes | yes | own sections | own sections |
| Create / reschedule / cancel | yes | yes | no | no |
| Record / correct results | yes | yes | own sections only | no |
| Publish results | yes | yes | no | no |
| Read own result | — | — | — | after publication only |

Source: `ROLE_PERMISSIONS` and `services/examination.py` **[V]**.

---

## 2. Relationship check (the requested chain)

| Link | Status | Evidence |
|---|---|---|
| Student → result | Yes. `examination_results.student_id` → `students.id`, `RESTRICT`. | **[V]** |
| Intake and program at assessment | Indirect and enforced. Eligibility joins enrollment → section (`academic_period_id`) and placement → offering. An examination has its own `academic_period_id` and optional `program_offering_id`. | **[V]** |
| Enrollment at the time of assessment | **Not stored on the result.** Eligibility is checked at write time against the current enrollment. The result row keeps no section, no enrollment and no offering. | **[V]** |
| Academic period | Yes, on the examination. | **[V]** |
| Course and program offering | Yes. Course is mandatory. Offering is optional. | **[V]** |
| Examination and assessment components | **Separate models, not linked.** `Assessment` belongs to one section and carries `weight` and `max_score`. `Examination` is an institutional event. Nothing joins them. | `models/academic.py`, `models/examination.py` **[V]** |
| Marks, maximum marks, weights | Score and `max_score` exist on the examination. `Assessment.weight` exists but applies to section assessments, not to examinations. No combined course mark is computed. | **[V]** |
| Final grade and grading rules | **Missing.** No rule table, no scale, no GPA, no pass mark, no derived letter. | **[V]** |
| Retakes and previous attempts | **Missing as a concept.** `superseded_at` records a correction, not a second attempt. There is no attempt number and no retake flag. | **[V]** |
| Result publication and student visibility | Yes, complete and enforced in the service. | **[V]** |

Consequence: an imported result can record a score and a staff-typed letter
grade. It cannot record which enrollment it belonged to, which attempt it was,
or how it contributed to a final grade.

---

## 3. Historical migration: what the module can and cannot do

### 3.1 Can do now

- Schedule a past-dated examination (no rule forbids a past `exam_date`). **[V]**
- Attach the correct sections of the 2025/2026 periods. **[V]**
- Record one score and an optional letter grade per student, one HTTP call at a
  time. **[V]**
- Correct a score with a reason and keep the history. **[V]**
- Publish results so students see them. **[V]**
- Audit each result and correction. **[V]**
- Show a staff dashboard and a student view. **[V]**

### 3.2 Cannot do now

| # | Limitation | Effect on the three intakes | Evidence |
|---|---|---|---|
| X1 | **No bulk result import.** No CSV, XLSX or JSON intake; no preview/apply; no row report. | A cohort of hundreds needs one request per student per paper. | **[V]** router has no import route |
| X2 | **Eligibility uses the current admission and placement.** A student whose admission is `COMPLETED`, `WITHDRAWN` or `CANCELLED` cannot receive a result, even for a paper sat in 2025. | If past admissions are migrated as completed, all historical results are refused with `EXAM_STUDENT_NOT_ELIGIBLE`. | `_student_may_sit()` in `services/examination.py` **[V]** |
| X3 | **No grading rules.** No pass mark, GPA, credit or transcript. | The institution must state the rules; V3 will not derive a final grade. | **[V]** |
| X4 | **No attempt model.** Corrections are not retakes. | A failed then passed paper cannot be represented as two attempts. | **[V]** |
| X5 | **No result export.** | Reconciliation against the exam office register must be done by hand or by SQL. | **[V]** |
| X6 | **No student-facing transcript.** Only per-examination published results. | Students cannot see a consolidated record. | **[V]** |
| X7 | **No assessment structure for historical courses.** Assessments and grades are per section and have no UI. | Reproducing coursework marks needs API calls only. | **[V]** |
| X8 | **Publication always stamps the current time.** | A historical publication date cannot be reproduced. | `publish_results` **[V]** |

X2 is the most important finding in this report. It is not a missing screen. It
is a rule that can refuse the migration itself.

### 3.3 The two grading records, stated plainly

V3 has two records that look similar:

1. `Assessment` + `Grade` (academic): a component of one section, with a weight,
   a maximum score and one grade per student. It has change history. It has no
   UI, no calculation and no link to examinations. **[V]**
2. `Examination` + `ExaminationResult`: an institutional event with one score
   per student and a publication gate. It has a full UI and tests. **[V]**

Neither is a transcript. Neither computes a course mark. The examination model
document says this is deliberate because the institution has not published the
grading rules. **[V]**

Do not merge them as part of the migration. The existing split is documented and
tested. Merging would change the grading model, which this audit is not
authorized to propose.

---

## 4. Test evidence

`apps/api/tests/test_examination.py` covers:

- shared examination across sections, and refusal of an empty section list;
- wrong intake, wrong subject, wrong offering;
- time window, room clash, student clash;
- eligibility from enrollment; dropped and outsider students excluded;
- student scope, teacher scope, teacher cannot create or publish;
- result recording, ineligible student, score above maximum, duplicate live
  result;
- correction supersedes and keeps the previous score; reason required;
- publication gate, publish twice refused, cancelled examination behaviour;
- dashboard counts and the permission matrix;
- placement and admission integration, including a moved student;
- page query cost.

These tests exist. They were not executed in this audit. **[E]**

No test covers a bulk result import, because no such feature exists. **[V]**

---

## 5. Minimal gap closure (not implemented)

Ordered by production risk. All of these need authorization.

1. **Decide how historical results are stored before writing any importer.**
   Either (a) historical admissions stay live until results are loaded, or
   (b) the eligibility rule gains a documented historical-results path. Option
   (b) is a business-rule change and needs university approval.
2. **Add a bulk result intake as a preview/apply pair**, modelled on the housing
   importer: file checksum, per-row report, one transaction, duplicate refusal,
   audit entry. It must call `record_result`/`correct_result`, not re-implement
   their rules.
3. **State the grading rules.** Pass mark, scale, GPA and credit rules are
   institutional decisions. Until they exist, V3 stores scores only. That may be
   enough for the pilot.
4. **Add a result export** (CSV, capped and audited) so the exam office can
   reconcile source against V3.

Items 1 and 3 are decisions, not code. Item 2 is the only code change that this
report recommends before loading historical results. It is also needed for the
2026 Fall semester, not only for history.

---

## 6. Verification that cannot be done read-only

| Check | Why it needs a write | Proposed safe method |
|---|---|---|
| Historical result accepted for a completed admission | Requires a result row | Create a test student with a `COMPLETED` admission, a section and an enrollment; call the result endpoint; expect the current refusal |
| Bulk import is atomic and repeatable | Requires rows | Rehearsal database only; import twice; compare counts |
| Publication date fidelity | Requires a publication | Publish in a rehearsal database and compare `published_at` with the source date |
| Transcript totals | Feature does not exist | No test possible until the rule is defined |

No such test was run.

---

## 7. Decisions needed

1. Which grading rules apply to the three intakes (pass mark, scale, GPA,
   credits), and who signs them?
2. Are historical admissions migrated as completed before results, or after?
   This decides whether the eligibility rule must change.
3. Does the pilot need historical results at all, or only 2026 Fall?
4. Is a bulk result importer approved as the smallest change?
5. Are retakes part of the record, or is one final score per paper enough?
