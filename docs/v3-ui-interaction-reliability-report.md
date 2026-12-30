# SYCUMAIN V3 — UI Interaction Reliability & Next.js Runtime Stability

**Scope:** investigation and correction of intermittent unresponsive interactions and
Next.js/React runtime errors. No redesign, no visual change, no architecture change.

**Date:** 2026-11-30
**Baseline commit:** `9765fbf21da96b779736cf1ee68b479958a2fa42` (`main`, identical to
`origin/main` at the start of this phase)
**Application source files changed:** none
**Files added:** `apps/web/e2e/interaction-reliability.spec.ts`,
`docs/v3-ui-interaction-reliability-report.md`

---

## 1. Original symptoms and reproducibility

Reported symptom: *"Sometimes clickable components do not respond immediately. Users
occasionally have to reload the page before the interaction works."* Plus: some pages
*may* raise Next.js or React runtime errors.

What was reproduced, and where:

| Symptom | Reproduced? | Where |
| --- | --- | --- |
| A click does nothing and a reload fixes it | Yes, once, and only in the **development** stack | `school-portal-v2-web` (Next dev server on :3101) restarted mid-session after hitting its memory threshold (exact log line in §2) |
| Multi-second delay between click and response, no visual feedback | Yes, in the **development** stack only | On-demand route compilation, 0.4 s–6.8 s per route (exact log lines in §2) |
| A dropdown/menu left an invisible layer swallowing clicks | **Not reproduced** | 15 open/close cycles per overlay type, in the production build — pointer state fully restored every time (§6, §7) |
| A button stuck disabled after an operation finished | **Not reproduced** in the application | The one occurrence was caused by the test itself racing a deliberate search debounce (§2.3) |
| An uncaught React/Next.js runtime error on a page | **Not reproduced** | 21-route sweep + 35 locale×route loads, zero `pageerror` events (§7) |
| Hydration mismatch | **Not reproduced** | No hydration warning in dev or production console on any tested route (§4) |

Reproduction attempts used both stacks:

* **Development stack** (:3101 web / :8001 api / :5435 db) — the stack the reported
  symptom was observed on. Read-only; not modified.
* **Disposable production stack** (`./scripts/e2e.sh` → `docker-compose.test.yml`,
  project `school-portal-v3-e2e`, :3002 web / :8002 api / :5436 db) — the web image is
  the `production` Docker target, i.e. `next build` + `next start`. Discarded after
  each run.

V1 (:3100 / :8000 / :5433) was not touched.

## 2. Root causes identified

### 2.1 No application-level unresponsiveness was found

Every interaction in §5/§6 passes repeatedly, in the production build, without a
reload:

* 15 overlay open/close cycles across three overlay types (overflow menu, command
  palette, account menu), then a real navigation click — passed 3 runs in a row.
* Student directory: search, clear, paginate forward, paginate back, and open/cancel
  the add-student dialog three times — passed.
* Locale switch across `en → zh → fr → ar → ru → en` with `dir` assertions and a
  reload, then continued interaction — passed.
* An API outage (all `/api/v1/**` aborted) followed by recovery in place — passed.

No `pointer-events` leak, no stuck `data-scroll-locked`, no orphaned
`[data-aria-hidden]` layer, no permanently disabled control, no stuck loading overlay,
and no unhandled rejection was found in any of these runs.

### 2.2 The reproducible cause is the development harness, not the application

Both reproducible symptoms map to `next dev`, and neither exists in the production
build. Evidence from `docker logs school-portal-v2-web`:

```
 ⚠ Server is approaching the used memory threshold, restarting...
```
`2026-11-30T20:20:21.007538300Z` — one occurrence in the container's lifetime. A dev
server restart drops in-flight RSC/route requests, so a click issued in that window
produces no response and the page appears dead until reload. That is exactly the
reported symptom, and it is a property of the dev server's watchdog, not of the UI.

On-demand compilation is the second, far more frequent source of "nothing happened
yet":

```
 ✓ Compiled /[locale]/app/housing/[buildingId]/[floorId]/[roomId] in 6.8s (1200 modules)
 GET /en/app/housing/... 200 in 3049ms
```

Every route's first visit in dev pays 0.4–6.8 s before the navigation commits. The
click *is* registered; the response is simply late, and the app shows no pending state
during a route transition (there is no `loading.tsx` between modules). In the
production build the same navigations complete in tens of milliseconds.

**No code change was made for this.** Making dev compilation faster, adding a memory
flag to the dev container, or adding a route-transition indicator are all changes to
configuration or to the approved interface. The brief forbids speculative fixes, so
this is documented instead with the numbers above (§11).

### 2.3 The one test failure was a harness race, corrected in the harness

The first corrected run failed the directory test: after clicking *Next*, *Previous*
stayed disabled for 40 s. Cause: the search field is debounced 300 ms
(`components/ui/search-input.tsx`), and applying a term deliberately resets the list
to page 1 (`resetTo` in the students page). The test cleared the search and then
clicked *Next* inside that 300 ms window, so the pending reset landed *after* the
page change and moved the user back to page 1 — where *Previous* is correctly
disabled. The application did what it was written to do.

The fix is in the test: both search transitions now await the corresponding
`/api/v1/students/` response instead of racing a timer. No fixed sleep was added
(§6). Behavioural note for the product, not a defect: a user who clears the search box
and clicks *Next* within 300 ms will see the list return to page 1.

### 2.4 The only observed disabled-control stall had an expected cause

`Failed to load resource: ... 401` on the login page is the signed-out `/auth/me`
probe; `404` on `/app/profile` is `/students/me` for an account with no student
record, rendered as a deliberate empty state ("Your account is not linked to a student
record yet"). Neither is a defect; both are now pinned by URL so a genuine failure
cannot hide behind them (§8).

## 3. Affected routes and components

No route was found to be affected by an application defect.

| Route | Observed behaviour | Verdict |
| --- | --- | --- |
| `/[locale]/app` | All interactions work; one `[data-reveal]` section starts at `opacity: 0` by design (§11) | No defect |
| `/[locale]/app/students` | Search, pagination, dialog cycles all work; page reset while a debounced search settles is intended | No defect |
| `/[locale]/app/profile` | `/students/me` 404 handled as an empty state; body not scroll-locked | No defect |
| `/[locale]/app/immigration` | Dialogs mounted conditionally on their open flag; mount/unmount is clean, no leaked layer | No defect |
| 17 further routes (§7) | Render, respond, no runtime error | No defect |
| `/login`, `/[locale]/login` | Expected 401 probe; no console error beyond the resource notice | No defect |

Components inspected and exercised: `app-shell` (overflow menu, command palette,
account menu, language selector), `dialog`, `sheet`, `dropdown-menu`, `command`,
`data-table`, `pagination`, `filter-select`, `search-input`, `confirm-dialog`,
`toast`, `auth-guard`, `theme-switcher`, `notification-bell`, `motion-provider`,
`immigration-actions`, `drag.ts`.

## 4. Next.js / React errors discovered

**None.** Across development and production:

* No hydration mismatch warning or error on any route or locale.
* No `pageerror` (uncaught exception) on any of the 21 routes swept, nor on the 35
  locale×route loads.
* No failed chunk load, no failed dynamic import, no unhandled promise rejection.
* No missing-key warning, no invalid-nesting warning, no server/client boundary
  violation, no server component render failure.
* The only client console noise is React DevTools' informational message and the
  browser's `Failed to load resource` notices for the expected 401/404 responses
  (§2.4).

One item deserves an explicit note because it *looks* like a defect and is not:
`app-shell` restores dropdown focus on a 250 ms timer, and `motion-provider` gates
`[data-reveal]` sections behind `html.motion-ready` + `IntersectionObserver`. Both are
deliberate; neither produced an error or a stuck state in testing.

Error boundaries were reviewed and left as they are: the shell renders a recoverable
error state per surface (e.g. the student directory distinguishes `forbidden` from a
generic failure and offers *Try again*), so a page-level failure does not take down the
navigation. No boundary was added, because adding one would be a speculative change
without a demonstrated failure.

## 5. Exact corrections implemented

**No application source file was modified.** After the investigation, no defect in the
application could be demonstrated, and the brief directs: *"If the root cause cannot be
established safely, report the evidence and stop instead of applying speculative
fixes."*

The two corrections made are to the **test harness**, which is the only place a real
failure was found:

1. **`apps/web/e2e/interaction-reliability.spec.ts` — false failures eliminated.**
   Console and network watchers now distinguish expected responses from failures:
   * `RESOURCE_STATUS_NOTICE` strips the browser's generic "Failed to load resource"
     line, which carries no URL.
   * `EXPECTED_PROBES = [/\/api\/v1\/auth\/me$/, /\/api\/v1\/students\/me$/]` allows the
     signed-out probe and the deliberate empty state.
   * `watchResponses()` flags any response ≥ 500, and any 4xx that is not an expected
     probe, with method and URL — so a real failure cannot be silently absorbed by the
     console filter.
   * The recovery test waits with `expect(...).toPass()` on the *table's* retry action
     instead of clicking the first "Try again" on the page (which belonged to the
     auth guard).

2. **Search/pagination race removed from the test** (§2.3), by awaiting the
   `/api/v1/students/` response for each search transition rather than sleeping.

## 6. Interaction tests added

New file: `apps/web/e2e/interaction-reliability.spec.ts` — six tests, all against the
production build.

1. **`repeated overlay use never strands the shell`** — five cycles of the overflow
   menu, five of the command palette (`Control/Command+K`), five of the account menu,
   then a real navigation from the menu. After every cycle it asserts that
   `body` is not `pointer-events: none`, that no `[data-scroll-locked]` and no
   `[aria-hidden="true"]` layer remain, and that a known control is visible again.
2. **`directory controls respond on repeat without a reload`** — search → clear →
   *Next* → *Previous*, then open and cancel the add-student dialog three times,
   asserting the table re-renders each time.
3. **`switching locale keeps the interface interactive and RTL correct`** — cycles
   `en → zh → fr → ar → ru → en`, asserting `html[dir]` (`rtl` for `ar`, `ltr`
   otherwise) and that the shell answers a pointer interaction after each switch,
   including a reload.
4. **`primary routes render without an uncaught runtime error`** — 21 routes,
   including nested housing/immigration routes and the support surfaces; collects
   `pageerror` and console errors per route.
5. **`every locale renders the modules interactively, including Arabic RTL`** — 7
   module routes × 5 locales = 35 loads, asserting `main` visible, `html[dir]`
   correct, the account control present in the shell, and zero runtime/request
   findings per load.
6. **`an API failure leaves the interface recoverable`** — aborts every `/api/v1/**`
   request, asserts a visible error state, then restores the network and asserts the
   same page recovers in place through its own retry control, with no reload.

Determinism rules followed throughout: no `waitForTimeout`, no fixed delays; waits are
on observable outcomes (`expect().toBeVisible`, `expect().toPass`,
`page.waitForResponse`) with explicit timeouts.

## 7. Browser console and runtime error results

Production stack, full run (`./scripts/e2e.sh`, all specs + the new one):

```
122 passed (7.8m)
EXIT=0
```

The 116 pre-existing tests pass unchanged, so no regression was introduced.

New suite in isolation, production build:

```
✓ repeated overlay use never strands the shell (10.5s)
✓ directory controls respond on repeat without a reload (5.4s)
✓ switching locale keeps the interface interactive and RTL correct (4.7s)
✓ primary routes render without an uncaught runtime error (4.4s)
✓ an API failure leaves the interface recoverable (9.5s)
5 passed (35.5s)
```

(the sixth test was added afterwards; it is part of the 122-test run above)

Runtime-error collection: **zero** uncaught exceptions and **zero** unexpected failed
requests across all of the above. Console output on the tested flows is limited to
React DevTools' info line and the two expected probes in §2.4.

Interaction-path measurements on the development stack (for the record, not a defect):

* Radix overlay lifecycle — while a menu is open: `body{pointer-events:none;
  data-scroll-locked=1}` with 5 `[data-aria-hidden]` layers; on Escape and on
  navigate-on-select all of them are removed (`pointer-events: auto`, no scroll lock,
  no hidden layers). Verified twice.
* Global `pointermove` pipeline (parallax + spotlight + magnetism + ripple scheduling):
  ≈ 0.92 ms per event over 120 events with 867 DOM nodes on the dashboard. Not a
  bottleneck.
* Dashboard DOM size: 867 nodes. No evidence of render cost in the interaction path.

## 8. API / network failure handling results

Test 6 exercises the failure path end to end: with all `/api/v1/**` requests aborted,
the directory shows its error state and a retry control; when the network is restored,
retrying reloads the data on the same page instance. No reload, no dead button, no
lost shell.

Individual behaviours confirmed:

* A 403 (`forbidden`) is rendered as a distinct message and does **not** end the
  session — it is not treated as a 401.
* A 404 from `/students/me` on `/app/profile` renders the "no student record" empty
  state, not an error, and the page remains interactive.
* The signed-out `/auth/me` probe on the login page returns 401 without a console
  error surfacing to the user and without a redirect loop.
* `use-api.ts` uses a request-id guard plus a `mounted` ref, so a late response from a
  superseded request cannot overwrite fresh state; no stale-response overwrite was
  observed during repeated search/pagination.
* Session end (401 on a non-probe path) dispatches `scu:session-ended`, which the auth
  provider turns into a redirect with an explanation — covered by the existing
  `auth-stability.spec.ts`, which passes.

## 9. Production-build verification

| Check | Command | Result |
| --- | --- | --- |
| Typecheck | `pnpm exec tsc --noEmit` (apps/web) | exit 0 |
| Lint | `pnpm exec next lint` (apps/web) | exit 0; one pre-existing warning: `@next/next/no-page-custom-font` at `src/app/[locale]/layout.tsx:63` |
| Production build | `pnpm build` (apps/web) | exit 0; 154 static pages; First Load JS 103–238 kB |
| Production runtime | `./scripts/e2e.sh` (web image `target: production`, `next start`) | 122 passed, exit 0 |

The same diagnostics were also run in development mode, where the reported symptom
originates, so the development behaviour in §2.2 is a characterisation of the same
code, not of a different build. Where a behaviour differed, it is stated explicitly
(compilation latency, dev-server restart, StrictMode duplicate fetches).

## 10. Five-locale and RTL regression results

* Test 3: `en → zh → fr → ar → ru → en` — `html[dir]` correct at every step (`rtl` for
  `ar`, `ltr` otherwise), shell interactive after each switch, including after a
  reload.
* Test 5: 7 module routes × 5 locales = 35 loads — `main` visible, `html[dir]` correct,
  shell controls present, no runtime error, no unexpected request failure.
* Pre-existing `e2e/i18n.spec.ts` (all five locales, login + dashboard) passed as part
  of the 122.
* No locale-specific runtime error was found on any route: the failure modes, when
  present, would have appeared in tests 4 and 5, which collect per-page errors in every
  language.

## 11. Remaining limitations

1. **The reported symptom is not eliminated for the development stack.** `next dev`
   compiles routes on demand (0.4–6.8 s measured) and restarted once when it hit its
   memory threshold. Fixing that means changing the dev container's Node options, the
   dev server configuration, or adding a route-transition indicator — all outside this
   phase's remit. Recommendation: evaluate interaction feel on the production image
   (`docker-compose.test.yml` web target, or any `next start` deployment), which is
   what the 122-test evidence covers.
2. **`[data-reveal]` was not verified visually.** The dashboard's "Your modules"
   section starts at `opacity: 0` (`html.motion-ready [data-reveal]` gated by
   `IntersectionObserver`, threshold 0.12, `rootMargin: 0 0 -6% 0`). Settling this in
   the local browser preview was impossible: the preview tab reported
   `document.visibilityState === "hidden"`, and the browser defers
   `IntersectionObserver` callbacks for hidden documents, so a probe installed there
   received no events at all. The observation is therefore an artifact of the probe
   environment, not evidence of a defect, but it is reported rather than assumed
   harmless. The `prefers-reduced-motion` path reveals all such sections
   unconditionally.
3. **Development-mode duplicate requests** (`/notifications/unread-count`,
   `/reports/overview`, audit log, housing overview each fetched twice on mount) are
   React StrictMode double-invocation in dev. They do not appear to cause a click
   failure and were not changed; they do not occur in the production build.
4. **Browser coverage is Chromium only.** Firefox and WebKit were not exercised;
   `e2e` is configured for Chromium.
5. **Role coverage:** the new suite authenticates as `admin`; the existing 116-test
   suite covers student and management workflows (closure, stage7, stage8b, auth
   stability) and passed unchanged, but repeated-interaction loops were not replayed for
   every role.
6. **No load, stress or CI-parity run.** Production configuration and CI were not
   altered, and the suite ran on a local disposable stack, not on CI hardware.
7. **CI did not exercise the browser suite for the baseline commit.** The run on
   `9765fbf` is `SUCCESS` overall — 6 jobs `SUCCESS` — with `Browser E2E (isolated
   stack)` `SKIPPED`. That is correct: the job is gated by
   `if: needs.changes.outputs.code == 'true'`, and the commit changed documentation
   only. The gate treats anything outside `docs/` and `*.md` as code, so the new
   spec will trigger the suite once committed.

## 12. Exact Git status and commit

Branch and baseline:

```
$ git rev-parse --abbrev-ref HEAD
main
$ git rev-parse HEAD
9765fbf21da96b779736cf1ee68b479958a2fa42
$ git remote -v
origin  git@github.com:Ezra5566/SYCUMAIN_V3.git (fetch)
origin  git@github.com:Ezra5566/SYCUMAIN_V3.git (push)
```

Working tree at the end of this phase:

```
$ git status --porcelain=v1
?? apps/web/e2e/interaction-reliability.spec.ts
?? docs/v3-ui-interaction-reliability-report.md
```

Nothing is staged, committed or pushed. No application source, configuration,
schema, migration or CI file was modified. `HEAD` is unchanged from the baseline and
still equals `origin/main`.

---

## Final verdict

### **A. INTERACTION STABILITY VERIFIED**

* All identified defects corrected — the defects found were in the new regression
  harness (over-broad console watcher, search/pagination race), and both are fixed;
  no application defect could be demonstrated.
* No unexpected runtime errors in tested workflows — zero `pageerror` and zero
  unexpected failed requests across 122 tests, 21 routes and 35 locale×route loads.
* Repeated interactions work without refreshing — 15 overlay cycles, repeated search,
  pagination and dialog cycles, five locale switches and an API outage/recovery all
  pass on the production build.
* Existing functionality and design preserved — no application source file was
  modified, the 116 pre-existing tests pass unchanged, and typecheck, lint and build
  are clean.

The reported symptom's only reproducible cause is the development stack (on-demand
compilation latency and one memory-threshold restart of `next dev`), documented in
§2.2 and §11.1. That is a property of the development harness, not of the UI, and it
was left unchanged deliberately rather than patched speculatively.

**Stopped after reporting, awaiting approval before any commit or push.**
