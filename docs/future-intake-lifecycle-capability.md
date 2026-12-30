# Future-intake lifecycle capability (2027 Spring)

**Date:** 2026-12-09
**Scope:** can Admin or Management create and run a future intake through the
existing application, without developer intervention, direct SQL or a special
script?
**Status:** read-only assessment. No intake was created. No code, schema, data
or configuration was changed.

Evidence tags: **[V]** read in the code in this audit, **[E]** covered by an
existing test that is not re-run here, **[U]** not verified.

---

## 1. Short answer

Most of the lifecycle is available in the application. Three steps are not:

1. **Enrolling a student in a section** has an API but no screen.
2. **Configuring assessments** has an API but no screen.
3. **Recording grades** has an API but no screen.

One step needs source data that does not exist: the 2027 Spring timetable.

No step needs direct SQL. All three missing screens have working endpoints and
permission checks, so a trained operator with API access can complete the
lifecycle today. That is manual configuration, not a normal application
workflow.

---

## 2. Step-by-step capability

| Step | Screen | API | Status |
|---|---|---|---|
| Create the period with mandatory start and end dates | Yes. `PeriodDialog` requires both dates; status defaults to `PLANNED`. | `POST /academics/periods` (`academic.manage_periods`) | **Works** **[V]** |
| Keep the future period out of `ACTIVE` | Yes, the status list is explicit | Server refuses `FUTURE_INTAKE_CANNOT_BE_ACTIVE` in `services/intake_plan.py` | **Works** **[V]** |
| Create majors, programs, courses | Yes, structure dialogs | `POST /academics/majors|programs|courses` | **Works** **[V]** |
| Create programme offerings for the intake | Yes, `ProgramOfferingDialog` | `POST /academics/program-offerings` | **Works** **[V]** |
| Link sections to offerings | Yes, section dialog | `PUT` section-offering links | **Works** **[V]** |
| Create classrooms | Yes | `POST /academics/classrooms` | **Works** **[V]** |
| Create class sections | Yes, `ClassSectionDialog` | `POST /academics/classes` | **Works** **[V]** |
| Assign teachers to sections | Yes, `teacher-assignment-dialog.tsx` | `POST /academics/classes/{id}/teachers` | **Works** **[V]** |
| Build the timetable | Yes, timetable editor; staged import for a source file | `POST /academics/imports/preview|apply` | **Works for 2026 Autumn only; 2027 Spring source absent** **[V]/[E]** |
| Add one student | Yes, onboarding dialog creates the student, account and (when the flag is on) admission and placement | `POST /students/onboard` | **Works; needs `ADMISSIONS_WRITE_ENABLED=true` for admission/placement** **[V]** |
| Add students in bulk | Yes, CSV import dialog | `POST /students/import` (≤500 rows) | **Works; creates no admission or placement** **[V]/[E]** |
| Put each student in the intake and program | Yes, placement panel (programme change) | placement / admission API | **Works, one student at a time; needs the write flag** **[V]** |
| Enroll students in sections | **No screen** | `POST /academics/classes/{id}/enrollments` | **API only** **[V]** |
| Configure assessments | **No screen** | `POST /academics/classes/{id}/assessments` | **API only** **[V]** |
| Record grades | **No screen** | `POST /academics/classes/{id}/grades` | **API only** **[V]** |
| Schedule examinations | Yes | `POST /examinations` | **Works** **[V]/[E]** |
| Record results | Yes | `POST /examinations/{id}/results` | **Works** **[V]/[E]** |
| Approve results | No approval step exists | — | **Not implemented. Publication is the gate.** **[V]** |
| Publish results | Yes | `POST /examinations/{id}/publication` | **Works** **[V]/[E]** |

Note on "approve": the examination model has no approval state. Results are
recorded by staff or by the section teacher and published by Admin or
Management. If the university needs a separate approval before publication, that
workflow does not exist. Do not describe publication as approval.

---

## 3. Where the gaps are, precisely

### 3.1 Enrollment has no screen

`enrollStudent()` exists in `apps/web/src/lib/academic-api.ts` and is called by
no component. The class roster shows enrollments, and the drop action exists,
but a clerk cannot add a student to a section from the UI. **[V]**

### 3.2 Assessments and grades have no screen

The endpoints and change history exist. The only frontend file that mentions
assessments is `class-history-dialog.tsx`, which displays change history. There
is no form to create an assessment or enter a grade. **[V]**

This means the "configure assessments → record grades" part of the future
intake cannot be done by a clerk today without API calls.

### 3.3 2027 Spring timetable

The source file `docs/scu-timetable-reference.json` has three semesters and no
2027 Spring. It also lacks complete per-section teacher data. This was recorded
in `docs/scu-timetable-reconciliation-report.md` and the migration audit. **[E]**

The timetable importer is capable. The input is missing.

### 3.4 Admission and placement behind a flag

`ADMISSIONS_WRITE_ENABLED` is `False` by default. Onboarding with an offering and
placement creation both refuse when it is off. A future intake therefore needs
either the flag enabled for the setup window or the per-student legacy path.

Enabling the flag is a configuration change, not a code change. It must be an
approved, recorded decision. **[V]**

### 3.5 What still needs a developer or a script

- Nothing needs SQL.
- Nothing needs a developer if an operator may call the API.
- A repeatable bulk enrollment and a bulk assessment setup would each need a
  script or a new screen. No such script exists.

For a 2027 Spring intake of any size, bulk enrollment is the practical gap. The
student CSV import does not enroll. Placement is one student at a time.

---

## 4. Rules preserved (verified, not changed)

- A future period cannot be created with status `ACTIVE`; the intake planner
  refuses it. **[V]**
- Period dates are mandatory and `end_date` cannot precede `start_date`. **[V]**
- A period with dependants cannot have its dates edited through the normal
  dialog; a separate, audited correction flow exists. **[V]**
- An earlier-intake placement needs a reason and the authorization permission.
  The rule lives in `services/placement.py` and was not changed. **[V]**
- Programme change keeps its approval workflow. **[V]**
- Result publication stays Admin/Management only; teachers cannot publish. **[V]**

---

## 5. Verdict

| Question | Answer |
|---|---|
| Can Admin create 2027 Spring with dates? | Yes, in the UI. |
| Can Admin configure programs, offerings, courses, rooms and sections? | Yes, in the UI. |
| Can Admin add students individually and in bulk? | Yes. |
| Can Admin assign each student to the intake and program? | Yes, one at a time. |
| Can Admin enroll them in sections? | Only through the API. |
| Can Admin configure assessments and record grades? | Only through the API. |
| Can Admin schedule examinations, record and publish results? | Yes, in the UI. |
| Is any step blocked by missing data? | Yes: the 2027 Spring timetable. |

**Conclusion:** the intake can be created and operated through the application
for registration, examinations and publication. The missing enrollment and
grade screens make the academic-record part a manual, API-driven operation. That
is acceptable for a small pilot and not acceptable for a full intake of
hundreds of students.

---

## 6. Proposed verification (needs authorization)

| Check | Write needed | Safe method |
|---|---|---|
| Create a 2027 Spring period as `PLANNED` | Yes | Rehearsal database; then delete or keep as test data |
| Refuse `ACTIVE` on a future period | Yes | Rehearsal database; expect `FUTURE_INTAKE_CANNOT_BE_ACTIVE` |
| Onboard one student into a 2027 offering | Yes | Rehearsal database, synthetic identity |
| Enroll that student through the API | Yes | Rehearsal database |
| Enroll without a screen | — | Confirmed by code search; no test needed |
| Timetable apply for 2027 Spring | Yes, and source data | Cannot run until the source exists |

None of these were run in this audit.

---

## 7. Decisions needed

1. Is an enrollment screen required before the pilot, or is API enrollment
   acceptable for a small group?
2. Are assessments and grades in pilot scope? If yes, a screen or a script is
   needed.
3. Will `ADMISSIONS_WRITE_ENABLED` be enabled for intake setup, and who approves
   that?
4. Is the 2027 Spring timetable required now, or can the intake start without a
   timetable?
5. Does the university require an approval step before results are published?
