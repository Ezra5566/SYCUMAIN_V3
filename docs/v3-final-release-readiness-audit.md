# V3 Final Release Readiness Audit

**Date:** 2026-12-09
**Scope:** SYCUMAIN V3 (`SYCUMAIN_V2` working copy). Release candidate for a local
deployment at Shenyang City University.
**Method:** Read-only inspection of the working tree, the running containers, the
repository settings and GitHub Actions. One disposable production-shaped
deployment was built and started to prove the deployment path, then removed.
No application file was changed. No data was deleted. V1 was not touched.

**How to read the evidence tags**

| Tag | Meaning |
|---|---|
| **[V]** | Verified today, on this machine, by a command or a request whose output is quoted |
| **[P]** | Previous evidence: an earlier report or a GitHub run; accepted, not re-executed |
| **[A]** | Assumption; needs a decision or a confirmation |
| **[U]** | Unresolved; open question or open defect |

---

## 1. Release baseline

### 1.1 Repository **[V]**

| Item | Value |
|---|---|
| Git root | `…/SYCUMAIN_V2` |
| Branch | `main` |
| HEAD | `9765fbf21da96b779736cf1ee68b479958a2fa42` — *full chinese translations* (2026-11-30 13:42:44 +0800) |
| Origin | `git@github.com:Ezra5566/SYCUMAIN_V3.git` |
| Upstream | `origin/main`, equal to local `main` (no ahead, no behind) |
| Tags | **none** (no release tag exists) |

Working tree, `git status --porcelain=v1`:

```
 M docker-compose.yml
 M infra/docker/Dockerfile.web
?? apps/web/e2e/interaction-reliability.spec.ts
?? docs/v3-dev-server-stability-report.md
?? docs/v3-ui-interaction-reliability-report.md
```

Nothing is staged. Nothing was committed or pushed.

The two modified files are the Phase-2 development-server remediation: the dev
`CMD` moved into the image, the compose `command:` override removed, and pnpm
pinned in the Dockerfile. They do not change production behaviour.

### 1.2 Change since the last verified code state **[V]**

`8393713` (*ommit minor changes and readme*, 2026-11-29) is the last commit whose
**complete** CI run passed, including the browser suite (run `46325287928`).

```
git diff --name-only 8393713..9765fbf
```
→ 12 files, all `README*.md` and `docs/*.md`. **No source file changed after the
last green browser run.** The browser evidence below therefore still applies to
HEAD.

### 1.3 GitHub CI **[V]**

| Run | Commit | Result |
|---|---|---|
| `46361431074` (push to `main`) | `9765fbf` (HEAD) | 6 of 6 executed jobs **success**; `Browser E2E` **skipped** (documentation-only diff) |
| `46325287928` (push to `main`) | `8393713` | **all 7 jobs success**, browser suite included |
| `release.yml` | — | **never executed**; it has no run at all |

Jobs on HEAD: `Detect code changes`, `Backend (tests, lint, migrations)`,
`API contract (OpenAPI current)`, `Frontend (types, i18n, build, locales)`,
`Docker images and production composition`, `Security (advisories)`.

### 1.4 GitHub release configuration **[V]**

| Setting | Value |
|---|---|
| Environments (`staging`, `production`) | **none** (`total_count: 0`) |
| Repository variables (`DEPLOY_ENABLED`, `DEPLOY_PATH`, `APP_ORIGIN`) | **none** (`total_count: 0`) |
| Repository or environment secrets (`DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`) | **none** (`total_count: 0`) |
| Branch protection / ruleset on `main` | **none** (“Branch not protected”) |
| Published container images in GHCR | **cannot be listed**; the token has no `read:packages` scope, and no release run has ever pushed |

So CD is fully written and completely unexercised. `DEPLOY_ENABLED` is unset,
which means the `migrate` and `deploy` jobs would be **skipped**, not run.

### 1.5 Images and build reproducibility **[V]**

No production image had been built from HEAD before today. A clean build of the
production targets was made for the rehearsal:

| Image | Image ID | Digest | Size |
|---|---|---|---|
| `sycumain-v3-rc-rehearsal-api` (from `Dockerfile.api`) | `8d65af910999` | `sha256:8d65af910999f1e7…` | 848 MB |
| `sycumain-v3-rc-rehearsal-web` (from `Dockerfile.web --target production`) | `ec40d3b0337c` | `sha256:ec40d3b0337c6920…` | 515 MB (143 MB compressed) |

Both built without error from the working tree. Rehearsal images were removed
after the rehearsal. Nothing is pushed to a registry.

The pinned inputs are in the tree: `node:24-alpine`, `PNPM_VERSION=12.23.0`,
`python:3.11-slim`, `postgres:16-alpine`, `caddy:2-alpine`,
`clamav/clamav:stable` (a floating tag, see §5.2), `pnpm-lock.yaml` for the
frontend. The backend has **no lockfile** (`pyproject.toml` uses ranges), so the
API image is not byte-reproducible **[U]**.

### 1.6 Production composition **[V]**

`docker-compose.prod.yml` resolves with the committed template:
`docker compose --env-file .env.production.example … config` → exit 0.
Services: `postgres`, `clamav`, `api`, `web`, `caddy`, plus the one-shot
`migrate` and `provision-roles` behind the `tools` profile.

Only `caddy` publishes ports. `api`, `web` and `postgres` are reachable only on
the `internal` bridge. Volumes: `pgdata`, `documents`, `clamav_db`,
`clamav_run`, `caddy_data`, `caddy_config`.

### 1.7 Migrations **[V]**

| Item | Value |
|---|---|
| Head in the tree | `f3b7c2d9e6a1` (*late enrollment authorization*), from `apps/api/tools/schema_revision.py` |
| Development database `alembic_version` | `f3b7c2d9e6a1` — **in parity** |
| Development database size | 64 tables, 31 students, 34 users |
| Empty-database upgrade | 32 revisions applied, `f3b7c2d9e6a1`, 64 tables, exit 0 |
| `MIGRATION_CONFIRM` guard | **refuses** a production migrate when the variable is empty — verified message: *“MIGRATION_CONFIRM is required when ENVIRONMENT=production”* |

### 1.8 Running identities **[V]**

| Stack | Containers | Project | Notes |
|---|---|---|---|
| Development | `school-portal-v2-web`, `-api`, `-db` | `sycumain-v2` | Up 16 h; web 3101, api 8001, db 5435 |
| V1 | `school-portal-web`, `-api`, `-db` | `school-portal` | **Stopped** (exit 0, 5 days ago); data untouched |
| Rehearsal | project `sycumain-v3-rc-rehearsal` | — | Created, used and **removed** today |

Development volumes: `sycumain-v2_postgres_v2_data`, `sycumain-v2_web_next`,
`sycumain-v2_web_node_modules`. Production-shaped volumes do not exist on this
machine (the rehearsal used its own project name and was deleted).

### 1.9 Discrepancies found **[V]**

1. `docs/v3-release-baseline.md` is stale: it names HEAD `8467300` and migration
   head `c4d7e91b2f68`. The real values are `9765fbf` and `f3b7c2d9e6a1`.
2. `docs/deployment-v3.md` §5 says ClamAV “is an external dependency that this
   repository does not provision”. `docker-compose.prod.yml` **does** provision a
   `clamav` service. The compose file is correct; the sentence is out of date.
3. `infra/caddy/Caddyfile` routes `/docs`, `/redoc` and `/openapi.json` to the
   API, but the API answers **404** on those paths in production (the interactive
   docs are disabled). The routing rule and its comment are misleading.
4. `scripts/provision-db-roles.sh` refers to `scripts/verify-audit-grants.sh`,
   which does not exist in the tree.
5. The CI/CD document says the browser job is “red until the change is pushed”.
   It is green: run `46325287928` on `8393713` passed all seven jobs.

---

## 2. Production operational readiness

Each row states what was inspected and what was proven.

| Area | Finding | Evidence |
|---|---|---|
| PostgreSQL persistence | Named volume `pgdata` on `/var/lib/postgresql/data`; data survived a container restart (revision and user count unchanged) | **[V]** restart |
| Document persistence (production) | Named volume `documents` → `/app/var/storage`; `STORAGE_LOCAL_ROOT=/app/var/storage`; `/ready` reports `storage: ok` | **[V]** compose + `/ready` |
| Document persistence (development) | **Not volume-backed.** The API container bind-mounts `./apps/api:/app`, so uploads land in `apps/api/var/storage` on the host (3.3 MB). The name-sake volumes `sycumain-v2_documents` and `sycumain-v2_dev_documents` each hold 210 stale files and are mounted by nothing. `scripts/backup.sh` pointed at the dev project would archive stale data | **[V]** |
| ClamAV service | `clamav` service is healthy; the API reaches it (`zPING` → `PONG`); `daily.cld` was downloaded on 2026-12-09 | **[V]** |
| Signature updates | Works. But the compose variable `CLAMAV_NO_FRESHCLAM` is **not read** by the image — it reads `CLAMAV_NO_FRESHCLAMD`. The default is `false`, so freshclamd runs anyway; the setting is a no-op | **[V]** entrypoint |
| Backup | `scripts/backup.sh` produced a 253,586-byte custom-format dump, a 349-entry document archive and a SHA-256 manifest, written outside the volume | **[V]** |
| Restore verification | `scripts/restore.sh latest` restored into a scratch database: 64 tables, 1 revision, 0 missing objects, 0 checksum failures, live database untouched | **[V]** |
| Backup schedule, retention, off-host copy | **None.** `make backup` is manual. Retention and an off-server destination are operator policy | **[V]** |
| HTTPS / TLS | Caddy terminates TLS. Rehearsal used `Caddyfile.local` (Caddy internal CA). Public profile uses ACME, which needs a public name and ports 80/443 | **[V]** / **[A]** for the campus network |
| Security headers | `Strict-Transport-Security`, `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `COOP: same-origin`, `Permissions-Policy` all present | **[V]** |
| Secure cookie | `sycumain_session=…; HttpOnly; Max-Age=604800; Path=/; SameSite=lax; Secure` | **[V]** |
| Production secrets | No `.env*` file except templates is tracked. The production validator refused a short `SECRET_KEY`: *“Refusing to start with an insecure production configuration: SECRET_KEY must be a unique value of at least 32 characters”* | **[V]** |
| Demo credentials in production | `SEED_DEMO_DATA` is `"false"`; the validator refuses it otherwise. No demonstration account exists in a production database | **[V]** |
| Migration safety | Migrations never run on container start. The `migrate` job is profile-gated and needs `MIGRATION_CONFIRM` | **[V]** |
| Service dependencies | `api` waits for `postgres` and `clamav` health; `web` waits for `api`; `caddy` waits for `api` and `web`. All restart policies are `unless-stopped` | **[V]** compose |
| Logs, request IDs, readiness | JSON logs carry `request_id`, `status_code`, `duration_ms` and the real client IP. `/ready` returns `{database: ok, storage: ok}` | **[V]** |
| Disk space | Host has 302 GiB free. No log rotation: the Docker default `json-file` driver has no `max-size`, so logs can grow without limit | **[V]** / **[U]** |
| Admin bootstrap | `python -m app.cli bootstrap-admin --email …` created an administrator on a running stack; `must_change_password: true`; login returned 200 | **[V]** |
| Account recovery | Only admin-issued temporary passwords. `PASSWORD_RESET_DELIVERY=disabled`, so self-service email reset is off (no mail relay) | **[V]** / **[U]** |
| Startup / shutdown | `up -d` reached all-healthy in about 90 s, ClamAV first. No `stop_grace_period`; `stop` sends SIGTERM to a single uvicorn worker and one Next process | **[V]** |
| Production deploy order | `migrate → provision-roles → up` is documented, but **`provision-roles` fails as written** (see B2) | **[V]** |

---

## 3. Application readiness

| Area | Evidence | Status |
|---|---|---|
| Authentication, sessions, forced password change | Local production-shaped run: bootstrap → login 200 → `/auth/me` 200 → cookie flags correct. Full suite: 10 browser scenarios green on 2026-11-25; 122/122 browser tests green on the disposable production stack on 2026-11-30 | **[V]/[P]** |
| Roles: ADMIN, MANAGEMENT, TEACHER, STUDENT | Role navigation and deny paths in `phase8-auth-certification.spec.ts`, `smoke.spec.ts`, `institutional.spec.ts`; backend suite in CI | **[P]** |
| Student onboarding and imports | `admission-*.spec.ts`, backend import tests (CI) | **[P]** |
| Academic periods, offerings, sections, timetable | `institutional.spec.ts`, timetable reconciliation docs, backend tests | **[P]** |
| Enrolment and capacity | Backend tests (CI); `late_enrollment_authorization` migration | **[P]** |
| Attendance, assessments, grades | Backend tests; `attendance-commencement-backfill` docs | **[P]** |
| Housing, immigration, documents | `placement.spec.ts`, `immigration-cohort.spec.ts`, `closure.spec.ts`; storage and scanner proven **[V]** | **[P]/[V]** |
| Announcements, notifications, reports, audit | Audit log is append-only in the database (`d1e4a7b9c2f5`); grants restricted to SELECT/INSERT for the app role | **[V] schema / [P] UI** |
| Five locales and Arabic RTL | Served through Caddy: `en/zh/fr/ru` `dir="ltr"`, `ar` `dir="rtl"`, all 200 | **[V]** |
| Navigation, interaction, error recovery | `interaction-reliability.spec.ts` (6 tests) green on 2026-11-30; no uncaught errors | **[P]** |

No source file changed after the last green runs, so these results remain valid.
The one gap is that the browser suite has **not** been run against a production
image built from HEAD with a seeded database; production refuses demo seeding.
That gap is closed only by the full rehearsal in §4 with a disposable stack.

---

## 4. What the rehearsal proved

A production-shaped stack was built from the working tree and started under
project `sycumain-v3-rc-rehearsal`, with its own database, its own network
(`172.31.251.0/24`), `Caddyfile.local` and host ports 8080/8443.

| Step | Result |
|---|---|
| `docker compose … build api web` | success |
| `migrate` from empty | 32 revisions → `f3b7c2d9e6a1`, exit 0 |
| `provision-roles` as written | **failed** (`psql` socket error) — B2 |
| `provision-roles` with `PGHOST=postgres` | success; role created, audit grants applied |
| `up -d` | all services healthy; ClamAV healthy first |
| `/health`, `/ready` through Caddy | 200; `{"database":"ok","storage":"ok"}` |
| Five locale login pages | 200 with correct `lang`/`dir` |
| Login, `/auth/me` | 200 / 200; `must_change_password: true` |
| Backup + restore verification | pass, as in §2 |
| `compose pull` with `IMAGE_TAG=3.1.0` | pulled only `postgres`, `clamav`, `caddy`; **api and web are not images** — B3 |
| Teardown | containers, network and the six rehearsal volumes removed; development stack still up and healthy |

---

## 5. Confirmed blockers

> **Status 2026-12-10: B1–B4 are fixed and verified on a disposable stack.**
> The text below records the state at audit time, so it stays as evidence of what
> was wrong. The remediation, changed files and test results are in
> `docs/v3-release-blocker-remediation-and-rehearsal.md`. Nothing is committed.

**B1 — The production API image ships development documents.**
`.dockerignore` does not exclude `apps/api/var`. `COPY apps/api/ /app` therefore
bakes 248 files of development uploads (student photos, seed PDFs) and
`var/storage-test` into `/app/var/storage`. Two consequences: the image pushed to
GHCR carries development data, and Docker seeds a fresh `documents` volume with
that content — the rehearsal archive contained **349 entries** while the
`documents` table had **0 rows**.
*Fix:* add `apps/api/var` to `.dockerignore`. One line. Then rebuild and confirm
`find /app/var/storage` is empty.

**B2 — `provision-roles` cannot run, so the documented deployment stops.**
The service runs `psql` with no `--host` inside its own `postgres:16-alpine`
container, where no server listens: *“connection to server on socket
/var/run/postgresql/.s.PGSQL.5432 failed”*. Without the application role the API
cannot start, because `DATABASE_URL` uses `POSTGRES_APP_USER`.
*Fix:* add `PGHOST: postgres` and `PGPORT: "5432"` to the `provision-roles`
environment (or `--host postgres` in the script). Two lines.

**B3 — `release.yml` cannot deploy the images it publishes.**
`docker-compose.prod.yml` defines `build:` for `api`, `web` and `migrate` and no
`image:` and no `IMAGE_TAG`. The deploy step runs `compose pull` then `up -d`
with `IMAGE_TAG`. `pull` skips the three built services (proved: only the three
infrastructure images were pulled), and `up -d` would build from the source tree
on the host. The released artifact is never used, and the host must hold the full
source.
*Fix:* parameterise the three services, for example
`image: ${IMAGE_API_REPO:-ghcr.io/ezra5566/sycumain_v3-api}:${IMAGE_TAG:-local}`,
keep `build:` for local use, and pass `IMAGE_TAG` to `pull` and `up`. This is a
design change and needs approval.

**B4 — The fixed Compose subnet can collide.**
`PROD_NETWORK_SUBNET` defaults to `172.31.240.0/24`. On this host an old network
already uses that range and `up` failed: *“invalid pool request: Pool overlaps
with other one on this address space”*. The value is overridable, but nothing
tells the operator to check.
*Fix:* document the check in the runbook (done) and consider failing early with
a clearer message.

---

## 6. Non-blocking improvements

1. `HTTPS_PORT` other than 443 does not work. The compose file publishes
   `${HTTPS_PORT}:${HTTPS_PORT}`, but Caddy listens on 443 inside the container.
   The `Caddyfile.local` header recommends `HTTPS_PORT=8443`, which fails. The
   rehearsal needed an override of `8443:443`. Fix the mapping or the comment.
2. `CLAMAV_NO_FRESHCLAM` is ignored; the real name is `CLAMAV_NO_FRESHCLAMD`.
   Signature updates work by default, so this is clarity, not function.
3. Route `/docs`, `/redoc`, `/openapi.json` in the Caddyfile although the API
   returns 404 for them in production.
4. `scripts/provision-db-roles.sh` cites a missing `verify-audit-grants.sh`.
5. Development documents are not volume-backed, and two stale document volumes
   exist. Make the dev stack use a named volume so `backup.sh` and the volume
   listing are honest.
6. No backup schedule, retention policy or off-host copy.
7. No monitoring or alerting beyond `/ready` and JSON logs.
8. No log size limit on any service (`json-file`, no `max-size`).
9. `CLAMAV_IMAGE` floats on `:stable`; pin a version for reproducible releases.
10. `release.yml` uses `ssh-keyscan` (trust on first use) instead of a pinned
    host key.
11. No Python lockfile, so the API image is not reproducible.
12. Single uvicorn worker; no measured capacity for the campus load.
13. `docs/v3-release-baseline.md` and `docs/deployment-v3.md` §5 are stale.

---

## 7. Release verdict

> **Updated 2026-12-10.** B1–B4 and N1, N4, N8, N9 are fixed and verified. The
> production composition now pulls `IMAGE_TAG` images, provisions the database
> role over TCP, starts with a clean document volume, and refuses a conflicting
> subnet before startup. Verdict: **ready for a controlled local deployment
> rehearsal; not yet ready for institutional deployment**, because GHCR has never
> been published to, CD has never run, and no real host has been tested.
> Evidence: `docs/v3-release-blocker-remediation-and-rehearsal.md`.

**Verdict at audit time (2026-12-09): not ready for institutional deployment;
ready for a controlled local rehearsal after B1–B4 are fixed.**

* CI: **verified**. Green on HEAD (`46361431074`) and fully green on `8393713`.
* CD: **configured only, never executed**, and **not functional** as written (B3).
* Deployment procedure: **not executable as documented** (B2).
* Release image: **not clean** (B1).
* Backup and restore: **verified** on a disposable production-shaped stack.
* Application behaviour: **verified** on the disposable production stack
  (2026-11-30) and unchanged since.
* Local deployment for rehearsal: **blocked on B1–B4**; after those fixes it can
  be rehearsed in about one hour with the runbook.

### Exact files that need a change

| File | Change | Blocking | Status |
|---|---|---|---|
| `.dockerignore` | add `apps/api/var` | B1 | done |
| `docker-compose.prod.yml` | `PGHOST`/`PGPORT` for `provision-roles`; `image:` + `IMAGE_TAG` for `api`, `web`, `migrate`; `HTTPS_PORT:443` mapping; rename the ClamAV variable; add log rotation | B2, B3, N1, N2, N8 | done |
| `infra/caddy/Caddyfile`, `Caddyfile.local` | drop the docs routes, or state that they are absent in production | N3 |
| `infra/caddy/Caddyfile.local` (comment) | correct the `HTTPS_PORT=8443` advice | N1 |
| `scripts/provision-db-roles.sh` | remove the reference to the missing script, or add the script | N4 |
| `.github/workflows/release.yml` | log in and pull the migration image before `run --rm migrate`, then provision roles; print the running digest | B3 | done (host-key pinning still open, N10) |
| `docker-compose.yml` | named volume for the development document store | N5 |
| `docs/deployment-v3.md`, `docs/v3-release-baseline.md` | refresh to the current HEAD, migration head and ClamAV reality | N13 |

### Tests still required after the fixes

Done on 2026-12-10 (evidence in the remediation document): 1, 2, 3, 5.
Still required:

1. `./scripts/e2e.sh` on the release stack. Not run: no application source
   changed after the last green 122-test run.
2. One tag push in a scratch fork, to exercise `release.yml` end to end, against
   real GHCR and a disposable host.

### Prioritised remaining work (finite)

| # | Work | Size |
|---|---|---|
| 1 | B1: `.dockerignore` + rebuild + inspect | 10 min |
| 2 | B2: `provision-roles` host | 5 min |
| 3 | B3: image/`IMAGE_TAG` parameterisation, approved design | 1–2 h |
| 4 | B4 + N1: subnet and port documentation/mapping | 20 min |
| 5 | N8, N9: log rotation, pinned ClamAV image | 20 min |
| 6 | Re-run the deployment rehearsal as documented, plus `./scripts/e2e.sh` | 1.5 h |
| 7 | Server details, then a staging rehearsal on the real host | needs §3 of the architecture document |
| 8 | CD end-to-end in a scratch fork (tag, GHCR, approval gate) | 1 day, needs settings |

### Information needed about the real server

See `docs/v3-local-deployment-architecture.md` §2. In short: OS and version,
Docker/Compose version, CPU, RAM, disk and free space, whether the host can reach
the internet (ACME, ClamAV signatures, GHCR), DNS name and who controls it, TLS
decision, backup destination and retention, mail relay, administrator identities
and on-call owner.
