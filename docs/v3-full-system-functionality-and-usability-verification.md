# SYCUMAIN V3 — Full-System Functionality, Usability Verification and Handover

**Date:** 2026-11-27
**Verified baseline commit:** `af4e2be5f4f288935d6087dced6c2b5a4d25075b` ("test"), identical to `origin/main`
**Verified working tree:** `af4e2be` plus the uncommitted changes listed in §2.3
**CI on the baseline:** GitHub Actions run [45857531944](https://github.com/Ezra5566/SYCUMAIN_V3/actions/runs/45857531944) — **all seven jobs passed**
**Verdict:** **A. STABLE FOR INSTITUTIONAL USER ACCEPTANCE TESTING** — see §14 for its conditions

This report is the handover document for the verification phase. It records what was
actually exercised, what passed, what failed, what was fixed, what remains unverified,
and the two checklists the owner needs: a manual acceptance checklist (§15) and a
migration rehearsal checklist (§16). Production preparation is **not** part of this
phase and has not begun.

---

## 1. Scope and what "verified" means here

The question was not "does the test suite pass" — CI already answered that. The
question was whether the portal is genuinely stable, functionally complete enough, and
usable for institutional operation.

So the verification combined four independent kinds of evidence:

| Kind | What it establishes |
|---|---|
| GitHub CI on the exact commit | The pipeline, on a clean runner, with a fresh database and a disposable browser stack |
| A **live workflow harness** (178 checks) driving the running API as all four roles | That real workflows work end to end, and that the resulting **database state** is correct |
| The full API suite (1,119 tests) and the full browser suite (116 tests) | Regression breadth: every documented behaviour, in the project's own tests |
| Browser inspection of the running portal (desktop, mobile, Arabic RTL, three roles) | That the interface is navigable, translated, and legible to each role |

A page loading was never treated as a feature working: every workflow below was
exercised through its API and its effect was checked in PostgreSQL.

## 2. The verified baseline

### 2.1 Repository state

```
$ git status --porcelain=v1 -b
## main...origin/main
$ git rev-parse HEAD
af4e2be5f4f288935d6087dced6c2b5a4d25075b
$ git rev-parse origin/main
af4e2be5f4f288935d6087dced6c2b5a4d25075b
```

The working tree was clean at the start of this phase: HEAD and `origin/main` are the
same commit, and that is the commit CI ran on. Nothing was staged, committed or
pushed during this phase.

### 2.2 CI on that commit

Run `45857531944`, conclusion `success`, all seven jobs:

| Job | Result |
|---|---|
| Detect code changes | ✅ |
| Backend (tests, lint, migrations) | ✅ |
| API contract (OpenAPI current) | ✅ |
| Frontend (types, i18n, build, locales) | ✅ |
| Docker images and production composition | ✅ |
| Security (advisories) | ✅ |
| Browser E2E (isolated stack) | ✅ |

This supersedes the previous phase's verdict: the two defects that had only been
fixed locally (the academics period selection and the support-desk draft race) are
now executed on GitHub and green there.

### 2.3 Changes made during this phase

Four files, uncommitted and unstaged — the P1 fix of §9.1, its regression test, the
root README, and this report:

| File | Why |
|---|---|
| `apps/api/app/routers/immigration.py` | P1 fix: a student could PATCH their own immigration record directly |
| `apps/api/tests/test_institutional_governance.py` | Regression test for that fix |
| `README.md` | New: the system documentation requested in this phase |
| `docs/v3-full-system-functionality-and-usability-verification.md` | This report |

No frontend change was needed.

Nothing else was modified. No data was migrated, no database was dropped, no
repository setting was touched.

### 2.4 V1 isolation

The V1 reference portal was running throughout on its own stack
(`school-portal-db`/`api`/`web`, ports 5433/8000/3100) and was never contacted except
to confirm it was still up. The API and the test fixture both refuse the V1 database by
port, and every command in this phase targeted a V3 database only. No V1 file, row or
container was read or written.

### 2.5 Services used, and why

| Purpose | Stack | Ports | Used for |
|---|---|---|---|
| Development | `docker-compose.yml` (`sycumain-v2`) | 5435 / 8001 / 3101 | Browser usability, localization, RTL, latency sample — **read-mostly**, no destructive workflow |
| Disposable verification | `docker-compose.test.yml` (`school-portal-v3-verify`) | 5436 / 8002 / 3002 | The 178-check live workflow harness, including writes, imports and concurrency |
| pytest database | container on **5434** | 5434 | The full API suite; no application data |
| Migration check | throwaway container on **5499** | 5499 | Fresh `alembic upgrade head` + `alembic check` |
| Browser suite | `docker-compose.test.yml` (`school-portal-v3-e2e`) | 5436 / 8002 / 3002 | `./scripts/e2e.sh`, torn down with volumes afterwards |

The destructive workflow tests deliberately ran against the disposable stack, not the
development database, so the owner's development data is exactly as it was found.

## 3. Functional verification by domain

The live harness (`/tmp/v3verify/h.py`, reproduced in §3.8) authenticated as ADMIN,
MANAGEMENT, TEACHER and STUDENT and drove 178 checks. Final result: **178 / 178
passed**. Its assertions are behavioural: they check HTTP status *and* the resulting
row in PostgreSQL.

### 3.1 A — Authentication and account management (40 checks)

Verified: sign-in and role claims for all four roles; wrong password and unknown
account produce the same generic rejection; unauthenticated access is 401; sessions
persist across requests and are listed; **revoking other sessions** kills the other
tab while keeping the current one; logout invalidates the cookie server-side;
forced password change blocks every other endpoint until the password is changed and
then lifts; a one-time password is returned exactly once at provisioning; activating
an account requires the single-use link and the link cannot be reused; **admin-assisted
reset** issues a temporary password, revokes existing sessions and forces a change;
deactivation refuses login and kills the live session, reactivation restores it;
students cannot list accounts, teachers cannot create students, management cannot grant
roles, and role changes require a recorded reason; a student cannot read the audit log;
password-reset requests give no account-existence signal; **cross-origin POST is
refused** (`CSRF_ORIGIN_REJECTED`), including `Sec-Fetch-Site: cross-site` without an
`Origin` header.

Rate limiting was observed working during the run (HTTP 429 after repeated login and
activation attempts), which is why the harness clears the rate-limit table on the
disposable stack at start.

### 3.2 B — Student management (23 checks)

Verified: onboarding creates the student row **and** its login account atomically;
duplicate student numbers are refused; profile reads and edits persist; directory
search by number and by surname finds the record; status transitions
ACTIVE↔SUSPENDED work and an invalid status is rejected; a student reads their own
record but cannot change their own status, cannot read the account-admin view, and
cannot read another student (IDOR); a teacher's directory is a strict subset of the
admin's; CSV import accepts a file and **reports the duplicate row instead of
overwriting it**; the import template downloads; export returns a CSV; archiving sets
the record to `INACTIVE` (verified in the database) on a throwaway record so the
working student stayed active.

### 3.3 C — Academic management and timetables (35 checks)

Verified: periods (including rejection of end-before-start), majors, programmes,
courses, class sections (duplicate section refused by the unique constraint),
programme offerings, attaching a section to an offering, enrolment and duplicate
enrolment refusal, teacher assignment, timetable entry creation, assessment creation,
grade recording, score-above-maximum refusal (`GRADE_SCORE_OUT_OF_BOUNDS`), bulk
attendance and read-back, calendar coverage, and the timetable reconciliation report
(staff-only).

**Timetable independence — the focus area.** Three checks establish the property the
owner asked about:

* the shared institutional timetable returns the section that was scheduled;
* a **student** reading the institutional timetable for an offering receives entries
  even where the database shows **no enrolment** by that student in those sections;
* the student's *personal* timetable contains their enrolled section, and the student
  cannot read another student's personal timetable.

The interface states the distinction in its own copy ("This shared view is not limited
to your own enrolments"), and the API endpoint never consults enrolment — it filters
by period and offering only.

Teacher conflicts are refused (`TIMETABLE_TEACHER_CONFLICT`), which the harness hit
when it tried to double-book a teacher at the same hour.

### 3.4 D — Housing (20 checks)

Verified: building → floor → room → beds (a room's declared capacity creates exactly
that many beds); assignment; **double-assignment of an occupied bed refused**;
**two simultaneous claims on the same free bed — exactly one succeeds** and exactly one
live assignment exists afterwards; transfer ends the previous assignment and keeps
history; bed history readable; move-out frees the bed; overview totals agree with the
assignment table (`total_occupied` equals the count of open assignments); a student
cannot create buildings and cannot read another student's housing.

Contract note: `/housing/assignments` takes the **account id** (`students.user_id`),
not the student record id. The interface does the same; API clients must know it.

### 3.5 E — Immigration (13 checks)

Verified: profile write with a recorded reason, persistence, and a version row in
`immigration_profile_versions`; overview, export, reminders and the country reference;
expiring/expired documents surfaced in the overview; a **student submits a change
request**, the request is approved by staff, and the approved state is recorded;
a student's direct PATCH is now **refused** (§9.1).

Covered by the API suite rather than the live harness: re-import that must not
overwrite a verified difference (`test_import_cannot_overwrite_verified_difference`),
a matching re-import that is a no-op and never demotes official data
(`test_a_matching_reimport_is_a_noop_and_never_demotes_official_data`), and the legacy
cohort switch.

### 3.6 F — Documents and security (13 live checks + suite coverage)

Verified live: upload with a real PNG (the uploader validates bytes, not the
extension), a scan verdict recorded, authorised download returning identical bytes,
metadata, listing by student, the upload appearing in the audit log, staff removal, a
student reading their own document summary, a student unable to upload institutional
documents, a teacher without the student in scope unable to read the summary, **audit
`UPDATE` and `DELETE` refused by the database**, and audit entries carrying
before/after detail.

Covered by the API suite: EICAR upload rejected before storage with
`MALWARE_DETECTED`, an unscanned (legacy) document unable to enter review, content-type
mismatch, oversized, empty and text-named-PDF uploads. The test configuration uses the
`eicar-test` scanner stub; Phase 10 verified the same paths against a **real ClamAV
daemon** (§F of that report), which is the evidence for the production scanner.

### 3.7 G — Communication and administration (34 checks)

Verified: a multilingual announcement (en/fr/ar) is invisible to students while draft,
visible after publish, and the Arabic body is returned for `Accept-Language: ar`;
notifications list, unread count, mark-all-read and the count dropping to zero; a
student files a support ticket, staff reply publicly, staff add an internal note, the
student sees the reply and **never** the internal note, staff see both, the ticket is
resolved, statistics are readable, and a student sees only their own tickets; all five
reports readable by admin and refused to a student; management reads reports and the
audit log but cannot create an ADMIN account (STUDENT provisioning succeeds, ADMIN is
403); the audit interface and its filters work; the migration account report is
readable by admin; unauthenticated access to students, reports, audit, documents and
housing is 401.

### 3.8 Reproducing the live harness

The harness is not committed (it is verification scaffolding, not product code). It ran
against the disposable stack:

```bash
docker compose -p school-portal-v3-verify -f docker-compose.test.yml up -d --build
python3 /tmp/v3verify/h.py abcdefg      # A–G, 178 checks
docker compose -p school-portal-v3-verify -f docker-compose.test.yml down -v
```

If the owner wants it kept, it should be moved into `scripts/` and reviewed like any
other test; it was left out of the repository deliberately so this phase added no
unreviewed test infrastructure.

## 4. Role-based usability results

Each role was signed in through the real login page and inspected.

### ADMIN
**Navigation:** Dashboard, Students, Academics, Housing, Immigration, Announcements,
Reports, Settings in the rail, with Administration (accounts, audit, settings) and
specialist surfaces under "More" and in the dashboard's 18-module grid.
**Result:** every institutional surface is discoverable; the dashboard shows live
operational figures (28 students, 23 active, 8 within 30 days, 1,216 beds, 14 occupied,
51 enrolments, 5 classes, 341 audit rows). Actions are in context (Open reports,
Browse the student directory, Review). No dead end found.

### MANAGEMENT
**Navigation:** the operational set (students, academics, housing, immigration,
reports) without account administration.
**Result:** management can run the institution — create students, provision student
accounts, record attendance, manage housing and review immigration — and is refused
the administrative surfaces. The separation is enforced server-side, not merely
hidden: creating an ADMIN account returns 403 and admin accounts are absent from the
account list.

### TEACHER
**Navigation:** Dashboard, Students, Academics, Announcements, Settings, with nine
modules.
**Result:** the dashboard says plainly "Your account does not include institution-wide
reporting." The student directory shows 20 of 28 students (the assigned cohort), with
no create/archive/bulk actions. Attendance and grading are reachable for assigned
classes; no institutional reporting, no housing or immigration surfaces.

### STUDENT
**Navigation:** Dashboard, My profile, Announcements, Settings; "More" contains My
timetable, **Institutional timetable**, Attendance, Examinations, Notifications,
Support and Documents.
**Result:** the dashboard is a genuine personal view — next class, today's classes,
upcoming sessions, academic calendar, documents, support. The profile forwards to the
canonical record and exposes tabs for Overview, Academic, **Immigration**, **Housing**,
Timetable, Documents, Attendance, Support and Activity. The Immigration tab shows
verified cohort data, passport expiry with a day countdown, and a **Submit a change**
action instead of edit fields; the Housing tab shows building/floor/room/bed/status/
start date with no controls. The shared institutional timetable is reachable from
"More" and renders the cohort week.

**Cross-cutting:** loading, empty and error states were observed rather than assumed —
an offering with no sections shows an explicit "no sections yet" state with a
remediation hint; a student with no housing assignment gets a clear "no assignment"
answer rather than a permission error; the timetable grid scrolls inside its container
on a phone.

### Mobile
At 390×844: no horizontal page overflow on the timetable or the student directory; the
rail becomes a scrollable strip with a "More" sheet; the directory table scrolls inside
its own container (25 rows) with search still visible; cards stack in one column.

## 5. Languages and RTL

| Locale | Page renders | Translation | Direction |
|---|---|---|---|
| English | ✅ 200 | reference catalogue | LTR |
| Chinese | ✅ 200 | fully translated (`全校课表`, nav `工作台/学生/教学/住宿/出入境事务/通知公告`) | LTR |
| French | ✅ 200 | fully translated | LTR |
| Russian | ✅ 200 | fully translated | LTR |
| Arabic | ✅ 200 | fully translated (`الجدول الدراسي المؤسسي`) | **RTL** |

* `document.documentElement` on Arabic reports `lang="ar"` and `dir="rtl"`; computed
  direction is `rtl` for `<body>` and the navigation, whose alignment is `start`.
* A scan of rendered leaf nodes found **no mixed-language node** on the Arabic
  timetable page.
* No `MISSING_MESSAGE` marker on any of the five locale routes; the browser console
  showed no translation warnings.
* `check-i18n.mjs`: **2,670 keys in each of five locales, no gaps**, 145 runtime-composed
  keys resolve everywhere, every literal call resolves, and **all 225 backend error
  codes have a message** (52 of them reserved for codes the API does not yet emit).
* Announcements are translated per locale and the API returns the matching translation.

## 6. Accessibility

* `e2e/accessibility.spec.ts` is a practical WCAG 2.2 AA audit, not a conformance
  claim, and ran green in the browser suite: Tab reaches the email and password fields,
  the login form is operable by keyboard, a rejected sign-in produces an announced
  `role="alert"` with `aria-invalid` and `aria-describedby` on both fields, focus order
  and visibility are asserted, dialogs manage focus on open and return it on close,
  heading structure and table semantics are checked, contrast is sampled, RTL is
  asserted and 200 % text scaling is exercised.
* Global `:focus-visible` styling exists (`globals.css`), and interactive controls in the
  shell and login page carry explicit `focus-visible` rings.
* **Limitation:** real Tab traversal could not be driven from the preview panel in this
  session (key events did not move focus), so keyboard behaviour is evidenced by the
  Playwright suite executing in a real Chromium against the same build, not by manual
  keystrokes here.

## 7. Test execution results

| Check | Command | Result |
|---|---|---|
| Backend lint | `.venv/bin/python -m ruff check app tests tools` | ✅ All checks passed |
| Full API suite | `pytest -q` on `5434/school_portal_test_v2` | ✅ **1117 passed, 2 skipped** (17:00) |
| New regression test | `pytest tests/test_institutional_governance.py tests/test_immigration.py` | ✅ 68 passed |
| Typecheck | `npx tsc --noEmit` | ✅ exit 0 |
| Lint | `npx next lint` | ✅ exit 0 (one pre-existing custom-font warning) |
| Localization | `node scripts/check-i18n.mjs` | ✅ 5 locales × 2,670 keys, 225 error codes |
| Locale routes + RTL | `pnpm check:locales` | ✅ all 5 routes 200 with correct `lang`/`dir`; Arabic RTL verified |
| Migration from zero | `alembic upgrade head` on a fresh database | ✅ 32 revisions → **64 tables**, head `f3b7c2d9e6a1` |
| Model/migration parity | `alembic check` on that database | ✅ No new upgrade operations detected |
| Live workflow harness | 178 checks on the disposable stack | ✅ **178 / 178** |
| Browser suite | `./scripts/e2e.sh` (116 tests, 1 worker) | ✅ **116 passed, 0 failed** (8.1 m) |
| CI (baseline commit) | run `45857531944` | ✅ 7/7 jobs |

## 8. Security and data-integrity findings

**Verified controls** (each exercised, not read from source): server-side origin/CSRF
guard; `HttpOnly` session cookie with server-side revocation; forced password change;
single-use activation tokens; rate limiting on login/activation/reset; generic
responses that do not disclose account existence; role enforcement on every tested
boundary; object-scope checks that block IDOR for students (records, housing,
documents, timetables, immigration) and scope teachers to their cohort; **audit
immutability enforced by database triggers** (a direct `UPDATE`/`DELETE` on
`audit_logs` is refused); before/after audit detail; malware fail-closed uploads;
password/credential material never logged (`auth.login_failed` records a reason, never
the address or password).

**Data integrity:** duplicate student numbers refused; duplicate enrolment refused;
duplicate class section refused by a unique constraint; duplicate bed assignment
refused, including under two concurrent requests; score bounds enforced; grading,
attendance and enrolment writes land in the expected tables; archive transitions the
status column as documented.

## 9. Defects

### 9.1 RESOLVED — P1: a student could rewrite their own immigration record

**Found by:** the live harness (E10), then reproduced deliberately.

A student PATCHed `/api/v1/students/{own_id}/immigration` with
`{"passport_number": "HACK123"}` and received **200**, and the database really changed
(`immigration_profiles.passport_number` became `HACK123`). The reviewed path —
`POST .../immigration/change-requests`, with staff approval and verification — was
being bypassed entirely.

**Cause:** `_check_immigration_access()` in `apps/api/app/routers/immigration.py`
documents "STUDENT: own data only, **view only**" but its STUDENT branch returned
before consulting the `require_write` flag that ADMIN and MANAGEMENT branches honour.

**Impact:** passport, visa and residence-permit identifiers and expiry dates — the
values the institution reports to entry-exit authorities — could be changed by the
student with no approval, no verification and no reviewer notification. Data-integrity
and compliance impact: P1.

**Fix:** the STUDENT branch now refuses a write with 403 and a message directing the
student to the change-request flow. Six lines of guard, no behaviour change for staff.

**Regression test:** `test_student_cannot_patch_official_immigration_record` asserts the
403, the error code, and that the stored passport number is unchanged.

**Re-verification:** the two affected test modules pass (68 tests); the full API suite
passes (1,117); the live harness check E10 now passes (403) and the change-request path
(E9/E11/E12) still works end to end.

### 9.2 RESOLVED (earlier phase, now CI-confirmed)
The academics period selection and the support-desk draft race, fixed in the previous
phase, are green on GitHub in run `45857531944`.

### 9.3 OPEN — P2

1. **Six frontend advisories** (3 high, 3 moderate, 0 critical), all transitive under
   Next.js/Tailwind. CI blocks only on critical. The coordinated Next.js upgrade is the
   fix; Dependabot PRs are open.
2. **Password-reset delivery is not wired to a mail provider.** Only admin-assisted
   reset, activation links and (in development) returned tokens work today. Institutions
   expecting self-service recovery need an email channel.
3. **Malware scanning needs the institutional clamd endpoint.** Until it is configured
   and reachable, uploads will be refused by design — which is safe, but means documents
   cannot be uploaded in production until that is done.

### 9.4 OPEN — P3

1. **Demo-account chips can go stale after rotation.** The login chips submit
   `NEXT_PUBLIC_DEMO_PASSWORD` (seed default `Sycumain2026!`). After
   `scripts/demo_accounts.py` rotates an account, that chip's password no longer
   authenticates; use the recorded credentials. Documented in the README.
2. **`/housing/assignments` takes an account id** while most endpoints take a student
   record id. Documented; the UI is consistent.
3. **`next lint` prints a deprecation notice** (Next.js 16 removes `next lint` in favour
   of the ESLint CLI) and one custom-font warning in `[locale]/layout.tsx`.
4. **`alembic upgrade head --sql` (offline mode)** is broken at an old revision;
   online migrations are unaffected and are what CI and deployments use.
5. **Branch protection is not configured**, so CI is not a merge requirement.

### 9.5 Not a defect, worth knowing
The header rail intentionally omits timetable, attendance, examinations, support and
documents; they live under "More" (and, for admins, in the module grid). Nothing is
unreachable, but a first-time user may look for them in the rail.

## 10. Performance

No stress testing was performed. A read-latency sample was taken against the
development stack (28 students, 341 audit rows) while the API suite was also running on
the same machine, so these are pessimistic:

| Endpoint | Median | Max |
|---|---|---|
| `/auth/me` | 7.7 ms | 8.5 ms |
| `/students/?page_size=25` | 41.5 ms | 58.7 ms |
| `/reports/overview` | 80.5 ms | 228 ms |
| `/housing/overview` | 38.1 ms | 112 ms |
| `/immigration/overview?page_size=25` | 32.1 ms | 121 ms |
| `/audit?page_size=50` | 8.8 ms | 11.1 ms |
| `/notifications/unread-count` | 6.8 ms | 7.4 ms |

This is consistent with Phase 10's conclusion: at institutional data volumes the
portal is bound by database round trips, and the Phase 10 index and query work removed
the pathological cases. Phase 10's measured figures (its §D) remain the reference for
capacity planning; this sample only confirms no regression at this data size.

Operational logs: **zero tracebacks** in the last 4,000 API log lines and no errors in
the web container log during the session. One `Invalid HTTP request received` warning
came from a port probe, not from the application.

## 11. Features not verified in this phase

| Feature | Why | Where the evidence is |
|---|---|---|
| Real ClamAV scanning through a live clamd | The live stacks use the `dev-clean`/`eicar-test` stubs | Phase 10 §F verified against a real daemon; API suite covers infected/unscanned paths |
| Email delivery of reset or activation messages | No mail provider is configured | Documented limitation; admin-assisted paths verified |
| TLS termination, ACME certificates, Caddy routing | No production deployment exists | `docs/deployment-v3.md` §2 documents the arrangement; unexercised |
| S3 object storage backend | Live runs used local storage | Configuration documented; not exercised here |
| Institutional data migration | Out of scope; reserved for the owner's rehearsal | `docs/data-migration.md`; checklist in §16 |
| Load beyond the synthetic cohort | Out of scope (no uncontrolled stress tests) | Phase 10 §D |
| Backup → restore of a real institutional dataset | Only non-destructive verification is in scope | Phase 10's rehearsal and `docs/deployment-v3.md` §6; `restore.sh` verifies into a scratch database |

## 12. Data and environment preserved

* Development database (5435) untouched apart from normal read traffic; the workflow
  writes went to the disposable stack.
* pytest database (5434) is a schema the fixture creates and drops; it holds no
  application data.
* The disposable verification stack and the browser stack were removed with their
  volumes; the migration-check container was removed.
* V1 stack untouched.
* No staged files, no commits, no pushes, no branch or GitHub setting changes, no
  deployment, no CD activation.

## 13. Verdict rationale

Every core workflow was exercised end to end and produced the correct database state.
The single P1 found — a genuine authorization hole on institutional data — was fixed,
and the fix is covered by a regression test and re-verified in the full suite and the
live harness. The remaining open items are known limitations (dependency advisories,
email delivery, production clamd, branch protection) rather than broken workflows, and
none of them blocks accepting the system for institutional user-acceptance testing.

This is **not** a statement that the portal is production-ready. Production needs the
migration rehearsal, a real clamd endpoint, TLS on the institutional host, a restore
drill on real data, and a deployment — none of which this phase performed.

## 14. Readiness verdict

**A. STABLE FOR INSTITUTIONAL USER ACCEPTANCE TESTING.**

Conditions attached to this verdict, all within the owner's control:

1. **Review and commit the P1 fix** (`immigration.py` + its regression test) before
   wider use. It is verified locally but not yet on GitHub; the next push should show
   the backend job green, which it will, since the full suite passes with it.
2. Run the manual acceptance checklist in §15, which covers what automation cannot
   judge: whether the workflows match office practice and whether the wording is right
   for the institution.
3. Run the migration rehearsal in §16 before any institutional data is loaded.
4. Decide the email-delivery and clamd questions (§9.3) before production.

## 15. Manual acceptance checklist

Print this and work through it on the development stack (`make up`, then
<http://localhost:3101>). Tick only what you personally observed.

### Access and accounts
- [ ] Sign in as ADMIN, MANAGEMENT, TEACHER and STUDENT; confirm each lands on a dashboard that makes sense for the role.
- [ ] Sign in with a wrong password; confirm the message does not reveal whether the account exists.
- [ ] Sign out, then press Back; confirm the portal does not show a signed-in page.
- [ ] As ADMIN, create a teacher account; confirm the one-time password is shown once and the account cannot use the portal until it is changed.
- [ ] As ADMIN, reset a password; confirm the user's existing session is ended.
- [ ] As ADMIN, deactivate an account; confirm sign-in is refused; reactivate it.
- [ ] Open the portal in two tabs, use "sign out other sessions", confirm the other tab is signed out.

### Students
- [ ] Onboard a student; confirm the record and the login exist and the student appears in the directory.
- [ ] Search for that student by number and by surname.
- [ ] Edit the phone number; confirm it persists after a refresh.
- [ ] Import a CSV with one new row and one duplicate; confirm the duplicate is reported rather than overwritten.
- [ ] As the student, confirm you can see your own record but cannot change your status.

### Academics and timetables (the focus)
- [ ] Create a period, a course and a section; schedule it.
- [ ] Open **Institutional timetable** as ADMIN for a programme offering; confirm every section of that offering appears.
- [ ] Sign in as a STUDENT who is **not** enrolled in one of those sections; open Institutional timetable; confirm the section is still visible.
- [ ] Open the student's own timetable; confirm it contains only their enrolled sections.
- [ ] Try to schedule two classes for the same teacher at the same time; confirm it is refused.
- [ ] Enrol a student into a historical intake's section; confirm a reason is required and recorded.
- [ ] Record attendance, create an assessment, enter a grade, and confirm each appears on the student's record.

### Housing
- [ ] Create a building, floor and room with capacity 2; confirm exactly two beds exist.
- [ ] Assign a student to a bed; try to assign a second student to the same bed; confirm refusal.
- [ ] Transfer the student to another bed; confirm the history shows both.
- [ ] End the assignment; confirm the bed becomes available and the occupancy figure drops by one.
- [ ] As the student, confirm you see your own room but no controls.

### Immigration
- [ ] Set a passport expiry 20 days away; confirm the countdown and the "expiring" grouping.
- [ ] As the student, confirm you can see your own record and **only** "Submit a change".
- [ ] Submit a change request as the student; approve it as staff; confirm the value changes and the verification status is recorded.
- [ ] Re-import an immigration batch containing an older value; confirm the verified value is not overwritten.

### Documents
- [ ] Upload a PDF or image; confirm it is stored and downloadable.
- [ ] Confirm a student cannot download another student's document.
- [ ] Confirm the upload appears in the audit log with before/after detail.
- [ ] With `MALWARE_SCANNER=clamav` and no clamd reachable, confirm uploads are refused (fail-closed).

### Communication and administration
- [ ] Draft an announcement with English, French and Arabic text; confirm students cannot see it until published.
- [ ] File a support ticket as a student; reply as staff; add an internal note; confirm the student never sees the note.
- [ ] Open the audit log; filter by action; confirm entries are read-only.
- [ ] Open each report and confirm the numbers match the directory you just used.

### Languages and layout
- [ ] Switch to Chinese, French, Russian and Arabic; confirm each page you use daily is fully translated.
- [ ] In Arabic, confirm the layout mirrors (navigation on the right, tables readable right-to-left) and nothing overlaps.
- [ ] On a phone (or a narrow window), confirm you can reach every module, the tables scroll inside their cards, and no page scrolls sideways.
- [ ] Use only the keyboard on the login form and one list screen; confirm focus is visible and the order is sensible.

### Before you sign this off
- [ ] The three P2 items in §9.3 have an owner and a date, or an explicit decision to defer.
- [ ] You have read §11 (features not verified) and are comfortable with what remains untested.
- [ ] The migration rehearsal in §16 is scheduled.

## 16. Migration rehearsal checklist (for you — not executed here)

The rehearsal is deliberately separate from this phase. Nothing below has been run.

### Prerequisites
- [ ] A host that is not production, with Docker and enough disk for a full copy of the source database **and** its documents.
- [ ] A verified backup of the source system (database dump + document store) taken with the institution's own tooling, plus its checksum manifest.
- [ ] The V3 release image tags (or the commit you intend to deploy) written down and immutable.
- [ ] The V3 `.env.production` file for the rehearsal host: its own `POSTGRES_DB`, `SECRET_KEY`, `APP_ORIGIN`, `MIGRATION_CONFIRM` equal to that database name, `SEED_DEMO_DATA` **off**.
- [ ] Decision recorded on what happens to records the migration cannot map (see `docs/data-migration.md`), and who signs it off.

### Safe test environment
- [ ] Bring up the production-shaped stack under a **separate project name** so it cannot touch any other stack:
      `COMPOSE_PROJECT_NAME=sycumain-v3-rehearsal docker compose --env-file .env.rehearsal -f docker-compose.prod.yml up -d`
- [ ] Confirm the API is reachable only through Caddy and that the database is not published.
- [ ] Confirm `SEED_DEMO_DATA` is unset/false — no demonstration data in a rehearsal of institutional data.

### Backup before touching anything
- [ ] Take a V3 backup immediately after first start, before any import:
      `COMPOSE_PROJECT=… COMPOSE_FILE=docker-compose.prod.yml COMPOSE_ENV_FILE=.env.rehearsal ./scripts/backup.sh`
- [ ] Verify it restores into the scratch database:
      `./scripts/restore.sh latest` → schema, row counts and document checksums all confirmed.
- [ ] Record the empty-state schema head: `docker compose … run --rm migrate python -m alembic current`.

### Execution
- [ ] Load the migrated data with the documented importer/console — not by hand-editing tables.
- [ ] For each import: preview first, read the report, then apply. Record counts before and after.
- [ ] Confirm the schema head after import and that `alembic check` reports no new operations.
- [ ] Create the first administrator through the documented bootstrap path; confirm no seeded accounts exist.
- [ ] Verify the audit log contains the import acts and refuses `UPDATE`/`DELETE`.

### Verification
- [ ] Spot-check 20 students across programmes and intakes against the source system (identity, passport, programme, housing, immigration expiry).
- [ ] Confirm student counts, enrolment counts and bed allocations reconcile with the source totals; record any difference and its cause.
- [ ] Sign in as each role; confirm each sees the right cohort.
- [ ] Open the institutional timetable for two offerings; confirm every scheduled section appears.
- [ ] Confirm documents open for a sample of students and that checksums match the source where they exist.
- [ ] Confirm expiring/expired immigration documents are grouped correctly.

### Rollback considerations
- [ ] Know the pre-migration head and the post-migration head; **a rollback must not cross a migration boundary** (see `docs/deployment-v3.md` §8).
- [ ] Preferred recovery is forward: fix, re-run the migration, restore only as a last resort.
- [ ] If a restore is required, `./scripts/restore.sh latest --live --with-storage` prompts for the database name; confirm the target name before typing it.
- [ ] Rehearse the rollback **once** on the rehearsal host, on purpose, and time it.
- [ ] Record who authorised the rollback and what data would be lost between the backup and the failure.

### Sign-off
- [ ] Rehearsal completed on: ____________
- [ ] Differences found and accepted by: ____________
- [ ] Ready for production preparation: yes / no
