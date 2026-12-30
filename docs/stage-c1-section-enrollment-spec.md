# Stage C1 — section enrollment UI

Status: implemented and tested, awaiting review. C2 was not started.

The staff academic console now has an enrollment dialog on every section card.
It calls the existing enrollment endpoints and does not add a second service or
a new business rule. Admin and Management hold the permission; Teacher and
Student remain refused by the API.

## Changed files

New:

* `apps/web/src/components/academics/class-enrollments-dialog.tsx`
* `apps/web/e2e/enrollment.spec.ts`
* `apps/api/tests/test_enrollment_stage_c1.py`
* this document

Changed:

* `apps/web/src/app/[locale]/(protected)/app/academics/page.tsx` — trigger,
  permission flag and page refresh callback.
* `apps/web/messages/{en,zh,fr,ru,ar}.json` — 41 keys per locale under
  `academics.enrollmentDialog`.

No API, schema, migration, admission, examination, grading or import files
changed. No database migration was needed.

## UI workflow

1. Admin or Management opens `Academics`, finds a section card and presses
   **Manage enrollments**. The button is rendered only with
   `academic.manage_enrollment`.
2. The dialog lists sections in the same academic period, marks each with its
   remaining seats, and shows course, section code, capacity, current enrollment
   and linked programme offering for the selected section.
3. A student is found by name or number through the existing student directory
   search. Selecting one shows the recorded programme, intake, offering and
   status, and whether that programme matches the section's offerings. A
   mismatch is a warning, not a client-side refusal.
4. **Enroll student** calls `POST /academics/classes/{id}/enrollments`.
   The earlier-intake reason and reference fields are always available and are
   sent only when filled. A duplicate, a full section, a closed section or an
   invalid selection is reported in the dialog; server errors use the shared
   localized error mapping.
5. The roster shows every enrollment with its status and date. An active row
   has a **Drop** action. On success the dialog reloads the roster and calls the
   page's `refetch`, so the section card's count and fill bar update.
6. Loading, empty, success and failure states use the existing `LoadingState`,
   `EmptyState`, toast and error components.

The dialog is read-and-write, but all rules stay on the server: the client does
not create enrollment rows, change counters or bypass authorization.

## APIs and permissions reused

| Call | Purpose |
| --- | --- |
| `GET /academics/classes` | section list and live `enrolled_count` |
| `GET /academics/classes/{id}/enrollments` | roster |
| `POST /academics/classes/{id}/enrollments` | enroll |
| `POST /academics/classes/{id}/enrollments/{enrollment_id}/drop` | drop |
| `GET /students?search=` | student search |
| `GET /students/{id}` | programme, offering and intake context |

Permissions are unchanged: `academic.manage_enrollment` is held by Admin and
Management, not by Teacher or Student. The backend route already enforced it;
the UI now hides the trigger for callers without it.

## Tests and results

Backend (`apps/api`):

```
./.venv/bin/python -m pytest -q \
  tests/test_enrollment_stage_c1.py \
  tests/test_academic.py \
  tests/test_integrity_remediation.py \
  tests/test_institutional_timetable.py \
  tests/test_platform.py \
  -k "enroll or enrollment or roster"
```

**22 passed**, including the six new Stage C1 tests and the existing concurrent
enrollment tests (`test_concurrent_enrollments_never_overbook`,
`test_concurrent_enroll_and_drop_leave_consistent_counter`).

New API coverage:

* Admin enrolls, then the class list and roster reflect the new count.
* Management enrolls into an earlier intake with the required reason and
  reference.
* Teacher and Student get `403` on both enroll and roster.
* Duplicate enrollment and a full section are refused; the counter and active
  roster stay at one.
* Unknown student and unknown section are reported.
* Earlier intake without a reason returns `EARLIER_INTAKE_REASON_REQUIRED`;
  with a reason the authorization fields are stored and returned.
* Section payload carries capacity, enrollment, period, course and programme
  context; section detail returns its linked offerings.

Browser (`./scripts/e2e.sh e2e/enrollment.spec.ts`, isolated disposable stack):

**5 passed**

* Admin enrolls, sees the success state and roster, closes the dialog and sees
  the card change to `1 of 10`.
* A duplicate selection shows the local refusal and disables **Enroll**.
* Management enrolls two students and drops one; the card count refreshes to
  `1 of 10`.
* Teacher sees no **Manage enrollments** button.
* The trigger renders in English, Chinese, French, Russian and Arabic.
* Arabic sets `dir="rtl"` and opens the Arabic dialog.

Other checks:

* `pnpm typecheck` clean.
* `pnpm lint` clean (one pre-existing custom-font warning).
* `pnpm i18n:check`: all five locales have 2,711 matching keys and all literal
  UI keys resolve. The check still reports nine pre-existing missing
  `HIST_MIGRATION_*` error messages from Stage A/B; Stage C1 adds none.
* The isolated E2E web image built successfully, which runs the production Next
  build.

## Security and regression findings

* No new endpoint, service, model, migration or permission.
* Transactional capacity enforcement and the section row lock are unchanged.
* Teacher and Student are refused by the API even if the trigger is forced.
* The dialog never writes counters directly; it reloads the server state.
* Existing enrollment, grade, examination and import tests stayed green.
* Student results, published examinations and historical batches were not
  touched.

## Remaining limitations

* Programme mismatch is shown as a warning only. The existing enrollment
  service does not enforce programme matching, and Stage C1 was not authorized
  to add a new eligibility rule.
* Duplicate and capacity responses from the API are plain `400` messages rather
  than stable error codes. The dialog prevents both cases locally; a race that
  loses at the server falls back to the localized generic validation message.
* The section selector loads the first 100 sections of the period. A period
  with more sections needs paging, which is outside C1.
* Student search returns the first 10 matches and has no "load more".
* The roster shows all statuses so dropped history stays visible; re-enrolling a
  dropped student is handled by the existing API.
