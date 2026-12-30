# SYCUMAIN V3 — Development-Server Stability Report

**Scope:** narrowly scoped follow-up on the `next dev` memory-threshold restart observed during the
UI interaction reliability phase. No application component, CSS, authentication, session handling,
schema or business logic was touched. No dependency was upgraded.

**Date:** 2026-11-30
**Baseline commit:** `9765fbf21da96b779736cf1ee68b479958a2fa42` (`main` == `origin/main`)
**Files added:** `docs/v3-dev-server-stability-report.md` (this report)
**Files modified:** none at diagnosis time. `docs/v3-ui-interaction-reliability-report.md` and
`apps/web/e2e/interaction-reliability.spec.ts` (six tests) are intact and were not edited.

> **Remediation applied later the same day**, after approval: `infra/docker/Dockerfile.web` and
> `docker-compose.yml` were changed and the development web service was rebuilt. Sections 1–9 record
> the diagnosis and the state *before* that work; **section 10 records what was changed, verified and
> what remains**.

---

## 1. Exact runtime versions

| Component | Declared by the repo | In the running dev container | In the isolated test image (built from the current Dockerfile) |
| --- | --- | --- | --- |
| Node | `engines.node: ">=24"` (`apps/web/package.json`), `.nvmrc` = `24`, `FROM node:24-alpine` | **v20.20.2** (`NODE_VERSION=20.20.2` in the image) | **v24.22.3** |
| Next.js | `"next": "15.5.29"`; lockfile `next@15.5.29` | **15.5.25** | **15.5.29** |
| React / ReactDOM | `^19.0.0` | 19.3.0 / 19.3.0 | 19.3.0 / 19.3.0 |
| Container command | image `CMD ["pnpm","run","dev:docker","--","--hostname","0.0.0.0"]` | `npm run dev:docker -- --hostname 0.0.0.0` (compose override) | `npm run dev:docker -- --hostname 0.0.0.0` |
| TypeScript | `^5.5.0` | (build-time only) | (build-time only) |

**The running development container has drifted from the repository.** It was created from an image
built `2026-11-25T07:22:18Z`, before the Node 24 / Next 15.5.29 pins: it runs Node 20 (which does
not satisfy `engines.node >= 24`) and Next 15.5.25, while the lockfile the current Dockerfile
installs resolves to 15.5.29. The container's `node_modules` live in the named volume
`web_node_modules`, which shadows the image's copy, so the drift survives every `up --build` until
that volume is replaced.

Two related reproducibility defects were found while testing this, neither of which is the cause of
the restart:

* **The image's own dev `CMD` is not runnable.** `pnpm run dev:docker -- --hostname 0.0.0.0`
  produces `next dev --port 3000 -- --hostname 0.0.0.0`; pnpm passes the separator through and Next
  reads `--hostname` as a project directory:
  `Invalid project directory provided, no such directory: /app/--hostname`. The compose stack works
  only because it overrides `command:` with `npm …`, which strips the separator.
* **`packageManager` is not declared**, so corepack downloads a pnpm build at every container start
  (`! Corepack is about to download https://registry.npmjs.org/pnpm/-/pnpm-12.23.0.tgz`) — an
  unpinned, network-dependent step in a path that is otherwise locked.

## 2. Resource limits and live usage

| Quantity | Value |
| --- | --- |
| Docker VM | 3.824 GiB total (`MemTotal` 4,106,280,960 B), 10 CPUs |
| Dev web container memory limit | **none** (`HostConfig.Memory=0`, `MemorySwap=0`, cgroup `memory.max=max`) |
| Dev web container CPU limit | none (`NanoCpus=0`) |
| Node default heap ceiling, Node 20.20.2 in this container | **2,006 MB** |
| Node default heap ceiling, Node 24.22.3 in this container | **2,150 MB** |
| Next.js restart threshold (80 % of the ceiling) | **≈1,605 MB** (Node 20) / **≈1,720 MB** (Node 24) |
| `NODE_OPTIONS` in the dev container | empty (no explicit heap flag) |

Live memory, development stack:

```
school-portal-v2-web   1.295 – 1.58 GiB / 3.824 GiB   (idle CPU 0.49 %)
school-portal-v2-api   144 MiB
school-portal-v2-db    32 MiB
chatbot-db-1           13 MiB
```

Process breakdown inside the dev web container:

```
PID    PPID   RSS        ELAPSED      COMMAND
21614  21589      4 KB   2-12:31:21   npm run dev:docker --hostname 0.0.0.0
21655  21614  15 MB      2-12:31:21   node .../next/dist/bin/next dev --port 3000 --hostname 0.0.0.0
6179   21655  1.34 GiB   0:48         next-server (v15.5.25)
```

The `next-server` child is 48 minutes old while its parent has been up two and a half days: the
server process has been respawned in place. That is the restart event from §3.

## 3. Evidence explaining the restart

The warning is emitted by Next's own dev-only guard. Installed source,
`/app/node_modules/next/dist/server/lib/start-server.js` lines 233–242:

```js
} finally{
    if (isDev) {
        if (_v8.default.getHeapStatistics().used_heap_size > 0.8 * _v8.default.getHeapStatistics().heap_size_limit) {
            _log.warn(`Server is approaching the used memory threshold, restarting...`);
            (0, _trace.trace)('server-restart-close-to-memory-threshold', …).stop();
            await (0, _trace.flushAllTraces)();
            process.exit(_utils.RESTART_EXIT_CODE);
        }
    }
}
```

It runs **after every request** (the `finally` of the request listener), compares live heap
(`used_heap_size`) against **80 % of the heap ceiling**, and exits the server process. The
`next dev` parent respawns it. Next's own documentation and issue tracker describe the intent
identically — the server is restarted *instead of being allowed to crash with an
out-of-memory error* ([vercel/next.js#83275](https://github.com/vercel/next.js/issues/83275),
tracking issue [#54708](https://github.com/vercel/next.js/issues/54708)).

Observed event, `docker logs -t school-portal-v2-web`:

```
2026-11-30T20:20:21.007538300Z  ⚠ Server is approaching the used memory threshold, restarting...
```

Corroborating facts:

* **One occurrence in the container's lifetime** (grep count = 1), and the container has been up
  since `2026-11-28T05:34:48Z`; the app log reaches back to `2026-11-25T07:22:20Z`. So the guard
  fired roughly 63 hours into a continuous development session.
* **The container did not restart.** `next-server` has a 48-minute uptime while `npm`/`next dev`
  show `2-12:31:21`; `State.OOMKilled=false`. The cost of the event is the loss of every in-flight
  request for the ~2 s the server is down, not a VM-level OOM.
* **Memory is genuinely close to the guard and continues to grow under use.** Measured on the live
  dev server:

  | Action | Container memory |
  | --- | --- |
  | before my measurements | 1.307 GiB (`next-server` RSS 1,462 MiB) |
  | after 10 requests over 5 routes (2 of them first-ever compiles) | 1.470 GiB |
  | + 3 rounds of 5 warm requests (15 requests, no new routes) | 1.576 GiB |

  The second and third rows are the discriminating evidence: growth continues at roughly
  **6 MiB per warm request** with no new route compiled, i.e. it is not only first-compile cost.
  RSS is not the guard's metric (V8 retains released heap), but at 1.58 GiB RSS the live heap is
  within a few hundred MiB of the 1,605 MB threshold — consistent with the guard firing during a
  long session.

### Distinguishing the four candidate explanations

| Candidate | Verdict | Evidence |
| --- | --- | --- |
| **Application memory growth (business logic, leak in app code)** | Not the primary cause | No unhandled errors, no growth tied to data volume; the growth tracks requests and compiled routes, and disappears entirely in production (§4) |
| **Compiler / dev cache memory** | **Primary cause** | Dev-only: production (`next start`) never exceeds 205 MiB on the identical workload. `next dev` compiles routes on demand and retains each route's module graph and webpack/RSC caches in the server heap; the app has 154 routes × 5 locales |
| **Container limit** | Not applicable | The container has no memory limit at all; nothing was throttled or killed |
| **Node heap limit** | **The proximate trigger** | The guard trips at 80 % of the *default* ceiling (2,006 MB on Node 20). That default is sized by Node from the VM's total memory (3.824 GiB), not from any container budget — so the ceiling is an artefact of the Docker VM size, and the dev cache exceeds it |

## 4. Development versus production interaction results

Same application code, same six interaction tests, same machine.

| Metric | `next dev` (running stack, port 3101) | `next start` (production image, port 3002) |
| --- | --- | --- |
| Six interaction tests | not run (would disturb the live stack, see §7) | **6 passed in 47.0 s**, exit 0 |
| Page load, first visit to a route | **0.63 – 3.58 s** TTFB (`/en/app` 2.9 s, `/en/app/housing` 3.58 s, `/en/app/immigration` 1.07 s; server log shows `/en/app/academics 200 in 5055ms`) | prebuilt; 21-route sweep completes in 5.0 s total (≈240 ms/route incl. full browser load), 35 locale×route loads in 8.0 s |
| Page load, warm | **116 – 225 ms** TTFB (`/en/app` 116–225 ms, `/en/app/students` 125–200 ms, `/en/app/profile` 116–159 ms) | ≈230 ms per full page load in the same sweep |
| Server memory under the workload | 1.3 → 1.58 GiB, growing | **peak 205.3 MiB**, settles to 81 MiB between tests |
| Memory-threshold warning | emitted once (§3) | **structurally impossible**: the guard is inside `if (isDev)`, and `next start` runs no compiler |
| Requests dropped mid-session | yes, around the restart | none observed in 122 tests |
| Interaction failures | none attributable to the app (§ previous report) | none |

The production side was measured by bringing up the disposable `docker-compose.test.yml` stack
(`school-portal-v3-e2e`, ports 5436/8002/3002) and sampling its web container every 4 s while the
six tests ran; the stack was discarded afterwards. The development stack was not restarted or
rebuilt.

## 5. Root cause

**Root cause (high confidence):** `next dev` compiles routes on demand and retains their module
graphs and compiler caches in the server process. On this application (154 routes, five locales)
that working set grows past 80 % of Node's default heap ceiling — 2,006 MB, a ceiling Node derives
from the 3.824 GiB Docker VM rather than from any container budget. Next's dev-only guard then
exits the server process to avoid an out-of-memory crash; the parent respawns it, and every request
in flight at that moment is lost. The user sees an interaction that does nothing until the page is
reloaded, because the reload reaches the freshly respawned server.

Contributing, not causal:

* The dev container runs Node 20 / Next 15.5.25 instead of the pinned Node 24 / Next 15.5.29, so the
  development environment is neither what CI builds nor what the repository declares.
* The Docker VM is small (3.824 GiB) for this container set, which is what makes the default heap
  ceiling — and therefore the guard — small.
* `CHOKIDAR_USEPOLLING=true` / `WATCHPACK_POLLING=true` make the watchers re-stat a bind-mounted
  tree continuously; this adds steady CPU and some memory but was not isolated as a major factor.

**Stated uncertainty**

1. `used_heap_size` of the live server process could not be sampled directly (no inspector attached;
   reading it would require starting the server with `--inspect`, i.e. restarting it, which was out
   of bounds). The 80 % crossing is inferred from the emitted warning plus the RSS trajectory.
2. The guard fired **once** in ~63 hours of session, so the frequency is low; I could not measure the
   interval between restarts.
3. The isolated A/B/C runs (§6) are three-route cold sessions, not multi-hour sessions; they prove
   the mechanism and the direction of the effect, not the long-run interval.
4. The isolated image has no bind mount and no polling watchers, so its absolute memory (~1.05 GiB
   after three cold routes) sits below the live container's 1.3–1.58 GiB. Comparisons in §6 are
   valid only between the isolated cases, which share that difference.

## 6. Isolated tests of candidate corrections

Environment: `docker build -f infra/docker/Dockerfile.web --target dev -t scu-devtest:node24 .`
(Node 24.22.3, Next 15.5.29, built from the current lockfile), run as a standalone container on
port 3102 against the existing dev API via `host.docker.internal:8001`, with its own baked-in
`node_modules` — no project volume, no bind mount, no effect on the running stacks. Each case
started fresh and served the same three cold routes (`/en/app`, `/en/app/students`,
`/en/app/profile`). The scratch image and containers were removed afterwards.

| Case | Configuration | TTFB (3 cold routes) | Heap ceiling | Guard threshold | Container memory |
| --- | --- | --- | --- | --- | --- |
| A | baseline (`next.config.ts` unchanged) | 2.876 s / 1.091 s / 0.972 s | 2,150 MB | 1,720 MB | 1.098 GiB (`next-server` 1,035 MiB) |
| B | `experimental.webpackMemoryOptimizations: true` (mounted from `/tmp`, repo untouched) | 2.947 s / 1.261 s / 0.886 s | 2,150 MB | 1,720 MB | 1.061 GiB (`next-server` 1,035 MiB) |
| C | `NODE_OPTIONS=--max-old-space-size=2560` | 2.880 s / 1.124 s / 0.897 s | **2,752 MB** | **2,202 MB** | 1.049 GiB |

Findings:

* **B is not a fix.** The documented, low-risk switch (`experimental.webpackMemoryOptimizations`,
  available since v15.0.0, present in the installed 15.5.25 and in 15.5.29) produced a difference
  inside noise — 1.061 vs 1.098 GiB, `next-server` RSS identical at 1,035 MiB, compile times
  unchanged. It targets a different growth source (duplicate strings in `webpack-sources`) and does
  not address this application's route-cache growth. Recommend **against** adding it.
* **C works as a mechanism.** The explicit ceiling raises the guard from ~1,720 MB to ~2,202 MB
  (verified via `v8.getHeapStatistics()`), leaves the guard **armed** (`grep` still finds the check
  in `start-server.js`), and does not change compile latency. 2,202 MB of heap plus ~0.4 GiB of
  Node overhead plus ~0.3 GiB for api/db keeps the worst case near 3.0 GiB of the 3.824 GiB VM, so
  the guard still fires before the VM is exhausted.
* **Node 24 / Next 15.5.29 build cleanly from the current lockfile** and serve the authenticated
  routes correctly, so replacing the drifted dev environment is safe from a build standpoint.

## 7. Recommended minimal correction

At diagnosis time none of these had been applied. Only R2 and the Dockerfile command correction were
later authorised; R1, R3 and R5 were **not** applied. See §10 for what was done and measured.

**R1 — Recommended, smallest effective change.** Give the dev server an explicit heap ceiling in
`docker-compose.yml` (web service, `environment:`):

```yaml
      NODE_OPTIONS: "--max-old-space-size=2560"
```

Moves Next's guard from ≈1.6 GiB to ≈2.2 GiB of heap, so a long session is far less likely to hit
it, while the protection stays active. Two lines of configuration, no application change.
*Risks:* the worst-case footprint rises by ~0.5 GiB on a 3.824 GiB VM shared with api, db and an
unrelated container; if the VM is not also given more memory, a runaway session could push the VM
into swapping before the guard fires. Pair with R3, or use a smaller value (e.g. `2048` →
threshold ≈1.9 GiB) if the VM cannot grow. Verified mechanistically in case C, not over hours.

**R2 — Recommended, environment hygiene.** Recreate the dev web container from the current image
with a fresh dependency volume, so development runs Node 24 / Next 15.5.29 like CI:
`docker compose build web && docker compose up -d --force-recreate web` after replacing the
`web_node_modules` volume. *Requires deleting the dependency-cache volume*, which is why it needs
explicit approval; it holds no data, only installed packages. *Risk:* a full `pnpm install` on the
next start, and the container briefly unavailable.

**R3 — Optional, host level.** Raise Docker Desktop's memory allocation from 3.8 GiB to 6–8 GiB.
No repository change; Node then sizes a larger default ceiling from the VM total. *Risk:* takes
memory from the rest of the host; affects every container, not just this one. Effect on the ceiling
was not measured on this machine (it would require changing the VM allocation, which restarts the
Docker VM and therefore the running stacks).

**R4 — Not recommended.** `experimental.webpackMemoryOptimizations: true`: measured no effect (§6 B).

**R5 — Deferred, needs its own phase.** Next.js **16.3** is the upstream fix: Turbopack memory
eviction and the dev filesystem cache are on by default there, with the Next team reporting "up to
90 % less memory" over long dev sessions, and `experimental.devMemoryThresholdRestart` allows
controlling the restart ([#96144](https://github.com/vercel/next.js/pull/96144)). It is a **major**
version jump from 15.5 and is **not** proposed here. Compatibility risks to assess before any
attempt: `next-intl` v4 plugin compatibility, React 19 peer ranges, `output: "standalone"` tracing
behaviour, `eslint-config-next` major, the Webpack→Turbopack dev switch for this app's
Tailwind/PostCSS pipeline, re-running all 122 browser tests, and the CI Node/Next matrix. A patch
bump 15.5.25 → 15.5.29 (R2) does **not** change this behaviour: the guard and the growth pattern are
present in both.

## 8. Status of the user's reported symptom

**Explained, reproduced in development, and absent in production.**

* **Explained:** the restart exits the server after every matching request, dropping in-flight
  responses; the reload the user performs reaches the respawned process, which is why reloading
  "fixes" it. Next documents this guard as deliberate protection against an OOM crash.
* **Reproduced:** one restart in the current development container
  (`2026-11-30T20:20:21Z`), with the respawned child process and the memory trajectory to match
  (§3). The *multi-second pause* before a response is reproduced on every route's first visit in
  development (`0.63 – 3.58 s`, up to 5 s for `/app/academics`).
* **Not reproducible in production:** the guard cannot run under `next start`, and the production
  server peaked at 205 MiB across the same six-test interaction workload, which passed in full.
* **Still unverified:** the exact interval between restarts, and whether the sustained growth seen
  over ~6 MiB per warm request is genuinely unbounded or V8 heap that would be released under
  sustained GC pressure. Measuring either requires instrumenting a dev server for hours
  (`--inspect` / `--experimental-debug-memory-usage`), which means restarting a stack this phase was
  told not to disrupt.

---

## 9. State at the end of this phase

```
$ git rev-parse HEAD
9765fbf21da96b779736cf1ee68b479958a2fa42        (= origin/main, unchanged)

$ git status --porcelain=v1
?? apps/web/e2e/interaction-reliability.spec.ts
?? docs/v3-ui-interaction-reliability-report.md
?? docs/v3-dev-server-stability-report.md
```

* Nothing staged, committed, pushed or deployed; no dependency, schema, config or source file changed.
* The six interaction tests and the earlier reliability report are byte-for-byte untouched
  (`interaction-reliability.spec.ts` 16,877 B; reliability report 20,958 B).
* The development stack was not restarted or reconfigured; its `next-server` is the same process
  (PID 6179) that was running before this phase. V1 was not touched.
* The disposable production stack was brought up once for the §4 measurement and discarded as
  designed. The scratch image (`scu-devtest:node24`) and its containers were removed; no project
  volume was created or deleted.

**Awaiting approval before applying R1, R2 or R3, or before any upgrade work under R5.**

---

## 10. Remediation applied (2026-11-30, after approval)

Sections 1–9 above are the diagnosis and the state before this work. This section is what was
changed, measured and left alone.

### 10.1 Changes

**`infra/docker/Dockerfile.web`** (2 changes, both in the shared base or the dev stage):

* Base stage: `RUN corepack enable` →
  `ARG PNPM_VERSION=12.23.0` + `RUN npm install --global pnpm@${PNPM_VERSION}`.
  The package manager is now an exact, image-baked version, so a container start performs no Corepack
  download. The pin is inside the image because pnpm 12 treats a `packageManager` field in
  `package.json` as a resolvable dependency and refuses `--frozen-lockfile` until the lockfile records
  it (`ERR_PNPM_FROZEN_LOCKFILE_WITH_OUTDATED_LOCKFILE` — hit and reverted, see below).
* Dev stage: `CMD ["pnpm","run","dev:docker","--","--hostname","0.0.0.0"]` →
  `CMD ["node","node_modules/next/dist/bin/next","dev","--port","3000","--hostname","0.0.0.0"]`.
  Exec form, no argument-forwarding layer, port 3000 bound on 0.0.0.0 inside the container.

**`docker-compose.yml`**: the web service's `command:` override was removed, so the image's own CMD is
what runs. Image and stack can no longer execute different commands.

**Attempted and reverted:** `"packageManager": "pnpm@12.23.0"` in `apps/web/package.json`. It made the
build fail at `pnpm install --frozen-lockfile`; regenerating `pnpm-lock.yaml` (a
`packageManagerDependencies` record) is dependency-file churn outside this task. The file is byte-for-byte
unchanged in the final diff.

**Not applied**, deliberately: R1 (heap ceiling), R3 (VM memory), R4 (webpack memory flag), R5 (Next 16).
No application component, CSS, authentication, session handling, schema or business logic was touched; no
dependency was upgraded.

### 10.2 Runtime versions before and after

| | Before (drifted container) | After (this remediation) | Declared by the repo |
| --- | --- | --- | --- |
| Node.js | v20.20.2 | **v24.22.3** | `>=24`, `.nvmrc` 24, `node:24-alpine` |
| Next.js | 15.5.25 | **15.5.29** | `15.5.29`, lockfile `next@15.5.29` |
| pnpm | none installed; Corepack downloaded 12.23.0 at every start | **12.23.0**, baked at `/usr/local/lib/node_modules/pnpm/pnpm` | CI `PNPM_VERSION: "12"` |
| React / ReactDOM | 19.3.0 | 19.3.0 (unchanged) | `^19.0.0` |
| Heap ceiling / guard threshold | 2,006 MB / 1,605 MB | 2,150 MB / 1,720 MB (no `NODE_OPTIONS` added) | — |

### 10.3 Volumes

Removed exactly one volume: **`sycumain-v2_web_node_modules`**. Before removal it was verified to
contain only a pnpm dependency tree (`node_modules` layout, `.pnpm`, `.bin`, package directories,
590.2 MB) and to have no attached containers. It was repopulated from the rebuilt image by
`docker compose up`, which is why the running container now has Next 15.5.29.

Preserved and untouched: `sycumain-v2_postgres_v2_data` (database), `sycumain-v2_web_next` (dev build
cache), `sycumain-v2_documents`, `sycumain-v2_dev_documents`, `sycumain-v2_dev_pgdata` (present on disk,
not attached to the running stack). No `compose down -v`, no prune, no global cleanup.

### 10.4 What the container runs now

```
Cmd      = ["node","node_modules/next/dist/bin/next","dev","--port","3000","--hostname","0.0.0.0"]
Entrypoint = ["docker-entrypoint.sh"]        (base image default, unchanged)
compose  = command: null                     (no override)
Mounts   = apps/web → /app, sycumain-v2_web_next → /app/.next,
           sycumain-v2_web_node_modules → /app/node_modules
Memory   = 0 (no limit, unchanged)   RestartCount = 0   OOMKilled = false
```

Startup log, first lines of the new container — no Corepack download, no warning, no error:

```
   ▲ Next.js 15.5.29
   - Local:        http://localhost:3000
   - Network:      http://0.0.0.0:3000
 ✓ Starting...
 ✓ Ready in 1997ms
```

Because Compose no longer overrides the command, this container *is* the test of the image's default
development command; the old broken `CMD` is not exercised by any path any more.

### 10.5 Memory measurements

| Point | Container | `next-server` RSS |
| --- | --- | --- |
| Startup, after `/en/login` served | **623.9 MiB** | 651 MB |
| After the six interaction tests (compiles for 21 routes + 35 locale-route loads) | **2.6 GiB** | 2,548 MB |
| After a further 15-test warm locale run | **2.173 GiB** | 2,067 MB (fell ~430 MiB) |
| Memory-threshold warnings since rebuild | **0** | — |
| `next-server` restarts | **0** (single PID for the whole session) | — |

For comparison, the same container before: 1.295 → 1.58 GiB over ~50 minutes of light use, one restart
at `2026-11-30T20:20:21Z`. The two are **not** a like-for-like comparison — the after-run compiled ~56
route instances in a few minutes, the before-run touched five routes — so the honest reading is: the
ceiling moved up 7 % (1,605 → 1,720 MB), no restart occurred under a much heavier short workload, and
the drop from 2.6 → 2.17 GiB shows the growth is not monotonic (V8 reclaims it). Nothing here supports
a claim about a 63-hour session.

### 10.6 Verification results

| Check | Result |
| --- | --- |
| Readiness | `/en/login` HTTP 200 after 2.0 s startup |
| Login + session | API login 200; authenticated SSR of `/en/app` 200; the six tests sign in through the UI and keep the session across navigation |
| Six interaction tests on dev | **6 passed (2.6 m)**, exit 0 — repeated overlays, directory search/pagination/dialog, locale switching with RTL, 21-route sweep, 35 locale×route loads, API-outage recovery |
| First attempt at the same six | 4 passed, 2 failed: `page.goto` timeouts at 45 s on the 21- and 35-route sweeps. Cause: cold Next 15.5.29 compile cache, seconds per first visit — the suite's 45 s default is calibrated for the production stack. Re-run with `--timeout=180000` and **no assertion changed** |
| Locale/RTL regression on dev | `e2e/i18n.spec.ts`: **15 passed (40.1 s)**, exit 0 (all five locales, `dir=rtl` for Arabic, switching, persistence) |
| Console / failed requests | Zero uncaught errors and zero unexpected failed requests: both are asserted per route by tests 4 and 5, which passed |
| Production image | `docker build --target production` succeeds after the base-stage change; Node 24.22.3, Next 15.5.29, `server.js` present |
| Full 122-test production E2E | not re-run in this phase (the production stage and `docker-compose.test.yml` are unchanged); the previous phase's 122-pass result stands |
| Unrelated services | API and DB container IDs and start times unchanged (`2026-11-27T08:20:56`); student rows 30 before and after; V1 not touched |

One deliberate deviation: the suite's `globalTeardown` retires every `STU-E2E-*` student through the API.
The development database holds exactly one such record, so running the teardown against it would have
flipped a real record to INACTIVE — a data mutation outside this task's authorisation. The teardown was
pointed at a closed port (`E2E_API_URL=http://127.0.0.1:9`), which makes it a no-op, while the browser
tests still ran against the real stack.

### 10.7 Remaining limitations

1. **No long-session evidence.** Verification covers ~8 minutes and 21 browser tests. The restart was
   observed after ~63 hours of use; this phase cannot show whether it recurs at that horizon.
2. **Headroom is thin.** The cold-compile peak reached 2.6 GiB of the 3.824 GiB Docker VM (api + db add
   ~0.2 GiB). The guard threshold is now 1,720 MB of heap. A larger VM (R3) remains the structural
   remedy; R1 was deliberately *not* applied, since raising the ceiling on this VM trades a graceful
   restart for possible VM-level pressure.
3. **`web_next` still holds cache written by Next 15.5.25.** 15.5.29 recompiled everything without an
   error, but the first start after a version change is slow (8 s for the login route) and it was not
   cleared — the task authorised only the dependency volume.
4. **The dev default timeout is 45 s**, calibrated for the production stack; dev runs need an override
   (`--timeout`) until the route cache is warm.
5. **Document storage is not volume-backed** in this development stack: the API writes to `var/storage`
   inside its container (`STORAGE_BACKEND=local`), and the `sycumain-v2_documents` /
   `sycumain-v2_dev_documents` volumes are not mounted by anything running. Pre-existing, unchanged here,
   and worth its own decision — recreating the API container would lose uploaded files.
6. **HMR was not explicitly exercised.** The new CMD binds 0.0.0.0:3000 and the source bind mount is
   unchanged, but a source edit's hot reload was not part of the verification.
7. `packageManager` is still absent from `apps/web/package.json` (see 10.1); hosts use their own pnpm.
8. **Next 16.3 remains the upstream fix** (R5) and still needs its own phase and approval.

### 10.8 Final git status

```
$ git rev-parse HEAD
9765fbf21da96b779736cf1ee68b479958a2fa42        (= origin/main, unchanged)

$ git status --porcelain=v1
 M docker-compose.yml
 M infra/docker/Dockerfile.web
?? apps/web/e2e/interaction-reliability.spec.ts
?? docs/v3-dev-server-stability-report.md
?? docs/v3-ui-interaction-reliability-report.md
```

Modified: `docker-compose.yml` (+2/-1), `infra/docker/Dockerfile.web` (+15/-4).
Nothing staged, nothing committed, nothing pushed, nothing deployed. No application dependency, UI file,
schema or migration was changed.

**Stopped after verification, awaiting review.**
