# SYCUMAIN V3 — International Student Management Portal

**English** | [简体中文](README.zh.md)

A single web portal for a university international office: student records, academic
delivery and timetables, campus housing, immigration compliance, documents, and the
institutional communication around them. It replaces the spreadsheets and separate
consoles the office used before, and keeps an immutable audit trail of who changed
what.

The portal is built for one institution (Shenyang City University), deployed on its
own infrastructure, and operated by four kinds of user: administrators, management
staff, teachers and students.

**Status:** verified as stable for institutional user-acceptance testing, with the
limitations listed in [§16](#16-known-limitations-and-outstanding-requirements).
It has **not** been declared production-ready: no institutional data has been
migrated and no production deployment has happened. See
[`docs/v3-full-system-functionality-and-usability-verification.md`](docs/v3-full-system-functionality-and-usability-verification.md)
for the evidence behind that statement.

---

## Contents

1. [System overview and purpose](#1-system-overview-and-purpose)
2. [Features and institutional modules](#2-features-and-institutional-modules)
3. [Architecture and technology stack](#3-architecture-and-technology-stack)
4. [Roles and permissions](#4-roles-and-permissions)
5. [Languages and RTL](#5-languages-and-rtl)
6. [Development prerequisites](#6-development-prerequisites)
7. [Local setup](#7-local-setup)
8. [Environment configuration](#8-environment-configuration)
9. [Docker Compose services](#9-docker-compose-services)
10. [Database and migrations](#10-database-and-migrations)
11. [Seed and synthetic data](#11-seed-and-synthetic-data)
12. [Testing and verification](#12-testing-and-verification)
13. [Document storage and malware scanning](#13-document-storage-and-malware-scanning)
14. [Backup and restore](#14-backup-and-restore)
15. [Operational safeguards](#15-operational-safeguards)
16. [Known limitations and outstanding requirements](#16-known-limitations-and-outstanding-requirements)
17. [Development, staging and production](#17-development-staging-and-production)

---

## 1. System overview and purpose

The international office at a Chinese university has to answer four questions about
every foreign student at once: *is their paperwork valid, where do they live, what are
they studying, and what needs a decision today?* Those answers live in different
places — the registry, the dormitory office, the entry-exit administration, and the
academic departments — and reconciling them by hand is where records drift.

This portal keeps them together:

* **One student record** carries identity, passport and residence-permit data,
  admission history, programme placement, housing assignment, enrolment and
  documents, with every change attributed and auditable.
* **Shared institutional structures** — academic periods, programmes, offerings,
  courses, sections, classrooms, the university calendar — are modelled once and
  reused by every workflow, including a shared institutional timetable and each
  student's personalised schedule.
* **Compliance work is first-class**: expiry countdowns, verification of official
  document values, reviewed change requests instead of silent edits, and a
  read-only audit log.
* **Access follows the role**, on the server as well as in the interface: a teacher
  sees the students they teach, a student sees their own record, management runs
  operations without administrating the system.

The interface is available in five languages, including Arabic right-to-left, and
targets WCAG 2.2 AA practices on its critical paths.

## 2. Features and institutional modules

| Module | What it does |
|---|---|
| **Authentication and accounts** | Session-cookie sign-in, server-side session revocation, forced first-login password change, admin-assisted password reset, single-use activation links, account enable/disable, role assignment with a recorded reason, self-service password recovery when a delivery channel is configured. |
| **Students** | Onboarding that creates the record and its login account in one transaction, profile editing, passports/IDs, directory search and filters, CSV import with preview and duplicate reporting, CSV export, status transitions, archiving, photo upload, self-service profile. |
| **Admissions** | Admission episodes per intake, migration console for legacy data, verification acts by authorised staff, programme/placement change requests with approval, intake-date corrections, commencement dates and their corrections. |
| **Academics** | Academic periods, majors, programmes, programme offerings, courses, class sections, classrooms, enrolments (with mandatory authorisation for earlier intakes), teacher assignment, assessments, grades, attendance, calendar/vacation days, reconciliation reporting, catalogue import with preview → apply → rollback. |
| **Timetables** | The shared **institutional timetable** shows every section of a selected programme offering in a period, for any authenticated role, independent of what the viewer is enrolled in. The **personal timetable** shows only a student's enrolled sections. Teacher conflicts are refused. |
| **Housing** | Buildings → floors → rooms → beds, occupancy accounting, bed assignment, transfers, move-out, per-bed and per-room history, concurrent-assignment protection, bulk housing import. |
| **Immigration** | Passport, visa and residence-permit records with version history, verification status, expiry countdown, cohort overview and export, reminders, document attachments, reviewed change requests, re-import that preserves verified values. |
| **Documents** | Upload with server-side type/size validation and a mandatory malware scan, metadata, preview, download with authorisation, replacement with reason, review decisions, per-student summaries. |
| **Communication** | Multilingual announcements with publish/archive, per-user notifications, support tickets with staff replies and internal notes that students never see. |
| **Reporting and oversight** | Dashboards per role, student/academic/housing/immigration reports, audit log with filters and before/after detail, account administration, migration account report. |
| **Attendance and examinations** | Class attendance, absence recording/correction/cancellation, attendance percentages, examination scheduling, results with publication as an explicit act, corrections. |

## 3. Architecture and technology stack

```
Browser ──HTTPS──► Caddy ──► Next.js (standalone) :3000
                      └────► FastAPI / uvicorn     :8001
                                   └──► PostgreSQL :5432
```

| Layer | Technology |
|---|---|
| Frontend | Next.js 15 (App Router), React 19, TypeScript, Tailwind CSS, Radix UI, `next-intl`, TanStack Query patterns via a thin `useApi` hook |
| Backend | Python ≥ 3.11, FastAPI, SQLAlchemy 2, Alembic, Pydantic v2, psycopg 3, uvicorn |
| Database | PostgreSQL 16 |
| Documents | Local filesystem volume or any S3-compatible bucket (boto3 extra) |
| Malware scanning | ClamAV over TCP (clamd), with an explicit development-only stub |
| Web server | Caddy in the production composition (`infra/caddy/`) |
| Tests | pytest (API), Playwright (browser), ruff (lint), `tsc`/`next lint` (frontend) |
| Runtime versions | Node **24 LTS** (`.nvmrc`, `engines.node >= 24`, Docker base image and CI all agree), Python 3.11 |

Layout:

```
apps/api/          FastAPI application, Alembic migrations, pytest suite
apps/web/          Next.js application, Playwright suite, translation catalogues
infra/docker/      Dockerfile.api, Dockerfile.web
infra/caddy/       Caddyfile and local-CA Caddyfile
scripts/           e2e, backup, restore, demo accounts, load and certification helpers
docs/              engineering reports, deployment guide, migration documentation
docker-compose.yml         development stack
docker-compose.test.yml    disposable browser-test stack
docker-compose.prod.yml    production-shaped stack (TLS at the edge)
```

The frontend never talks to the database. Every request is authorized again by the
API; hiding a navigation item is a usability decision, never an access-control one.

## 4. Roles and permissions

Four roles exist, defined in `apps/api/app/permissions/constants.py` together with a
flat permission catalogue. The API checks permissions on every route; the scope
policy in `apps/api/app/permissions/scope.py` decides *which rows* a caller may see.

| Capability | ADMIN | MANAGEMENT | TEACHER | STUDENT |
|---|:--:|:--:|:--:|:--:|
| Institutional configuration, accounts, role changes | ✅ | — | — | — |
| Audit log | ✅ | read | — | — |
| Student directory | ✅ | ✅ | own students | own record |
| Create/onboard students | ✅ | ✅ | — | — |
| Provision **student** accounts | ✅ | ✅ | — | — |
| Provision staff accounts / grant roles | ✅ | — | — | — |
| Programmes, periods, offerings, sections | ✅ | ✅ | read | read |
| Timetable administration | ✅ | ✅ | read | read |
| Shared institutional timetable | ✅ | ✅ | ✅ | ✅ |
| Personal timetable | own | own | own classes | own |
| Attendance recording | ✅ | ✅ | own classes | — |
| Grades | ✅ | ✅ | own classes | own, when published |
| Housing records and assignments | ✅ | ✅ | — | own assignment |
| Immigration records | ✅ | ✅ | — | own, read-only |
| Immigration change requests | review | review | — | submit |
| Institutional reports | ✅ | ✅ | — | — |
| Announcements | ✅ | ✅ | read | read |
| Support tickets | all | all | own | own |
| Documents | all | all | scoped | own, read-only |

Notes that matter operationally:

* A student may **read** their own immigration record but may not edit it; changes go
  through `POST /students/{id}/immigration/change-requests` and require review.
* Management can create **student** accounts only. Attempts to create ADMIN,
  MANAGEMENT or TEACHER accounts are refused, and management does not see admin
  accounts in the account list.
* Housing assignment is keyed on the **account id** (`students.user_id`), not the
  student record id; the interface sends the right identifier.
* The permission matrix is enforced server-side and covered by the API suite; the
  navigation layer additionally hides surfaces a role cannot use.

## 5. Languages and RTL

Five locales ship together, each with a complete catalogue (`apps/web/messages/`):

| Locale | Code | Direction |
|---|---|---|
| English | `en` | LTR |
| Chinese (Simplified) | `zh` | LTR |
| French | `fr` | LTR |
| Russian | `ru` | LTR |
| Arabic | `ar` | **RTL** |

* Every locale carries the same 2,670 translation keys; `node
  apps/web/scripts/check-i18n.mjs` fails on any gap, on unresolved literal or
  dynamic keys, and on any backend error code without a message.
* Arabic sets `lang="ar"` and `dir="rtl"` on `<html>`; navigation, tables, forms and
  dialogs mirror correctly.
* The interface language is chosen in the header and is part of the URL
  (`/en/app/...`, `/ar/app/...`), so a link opens in the language it was copied in.
* Announcements are translated per locale, and the API returns the translation
  matching `Accept-Language`.

## 6. Development prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Docker Desktop (or Docker Engine + Compose v2) | current | Runs the development, test and production compositions |
| Node.js | **24 LTS** | `apps/web/.nvmrc` contains `24`; `engines.node` is `>= 24` |
| pnpm | 12 (via `corepack enable`) | Used by CI and the Docker image; `apps/web/pnpm-lock.yaml` is the lockfile |
| Python | 3.11+ | Only needed for host-side API work and tests |
| Free disk | ~5 GB | Images, volumes, Playwright browsers |

The repository is self-contained: no external service account is required for local
work. TLS, email delivery and an external ClamAV host are production concerns.

## 7. Local setup

### 7.1 The quick path (Docker)

```bash
make up          # builds and starts db + api + web
make logs        # follow the stack
make down        # stop, keeping data
```

| Service | URL |
|---|---|
| Portal | <http://localhost:3101> |
| API | <http://localhost:8001/api/v1/health> |
| OpenAPI | <http://localhost:8001/docs> |
| PostgreSQL | `localhost:5435`, database `school_portal_v2` |

The API applies migrations on container start in the **development** composition and
seeds demonstration data (see [§11](#11-seed-and-synthetic-data)). The login page
shows development-only account chips for the four demo accounts.

### 7.2 Host-side development

```bash
# API
cd apps/api
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
export DATABASE_URL=postgresql://portal:portal@localhost:5435/school_portal_v2
.venv/bin/python -m alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --port 8001

# Web
cd apps/web
corepack enable
pnpm install --frozen-lockfile
pnpm dev            # http://localhost:3101
```

`make help` lists every supported target, including lint, typecheck, translation
checks, migrations and the browser suite.

## 8. Environment configuration

Configuration is environment variables, read by the API through
`apps/api/app/config/settings.py`. Templates:

* `.env.example` — development defaults and every optional switch.
* `.env.production.example` — the production composition's variables.

**Never commit a real value.** `.env`, `.env.production`, `.env.rehearsal` and
`.demo-credentials.json` are git-ignored; the CI security job fails if an env file is
committed.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL DSN. The API refuses the reference (V1) port. |
| `ENVIRONMENT` | `development`, `testing` or `production`; changes seeding and migration guards. |
| `SECRET_KEY` | Signing material for sessions. Must be generated per deployment. |
| `CORS_ORIGINS` | JSON list of trusted browser origins; also the origin-guard allowlist. |
| `SESSION_EXPIRE_MINUTES` | Session lifetime (default 7 days). |
| `SEED_DEMO_DATA` | Seeds demonstration data when true; production refuses it. |
| `DEMO_PASSWORD` | Password the demonstration accounts are seeded with (development only). |
| `PASSWORD_RESET_DELIVERY` | `disabled`, `dev` (token returned to the client) or a configured delivery channel. |
| `STORAGE_BACKEND` | `local` or `s3`. |
| `STORAGE_LOCAL_ROOT` | Directory for local document storage. |
| `MALWARE_SCANNER` | `clamav` or the development-only `dev-clean` stub. |
| `CLAMAV_HOST`, `CLAMAV_PORT`, `CLAMAV_TIMEOUT_SECONDS` | clamd endpoint and timeout. |
| `MAX_IMPORT_ROWS`, `MAX_IMPORT_SIZE_MB`, `MAX_EXPORT_ROWS`, `MAX_UPLOAD_SIZE_MB` | Intake and export limits. |
| `LOG_LEVEL`, `LOG_FORMAT`, `SLOW_REQUEST_MS`, `SQL_ECHO` | Logging; `SQL_ECHO` must stay off where parameters are personal data. |
| `ADMISSIONS_WRITE_ENABLED`, `ADMISSION_*_ENABLED` | Gate the phased admission features. |
| `ADMISSION_COHORT_SOURCE` | `POINTER` (current model) or `LEGACY` (read-only rollback). |
| `ACTIVATION_LINK_BASE`, `ACTIVATION_RETURN_LINK` | Base URL used in activation links. |
| `MIGRATION_CONFIRM` | In production, must name the database being migrated. |
| `APP_ORIGIN`, `SITE_ADDRESS`, `ACME_EMAIL`, `HTTP_PORT`, `HTTPS_PORT`, `POSTGRES_*`, `PROD_NETWORK_SUBNET` | Production composition and edge TLS. |
| `BOOTSTRAP_ADMIN_EMAIL` | First administrator created by the production composition. |

## 9. Docker Compose services

| File | Purpose | Published ports |
|---|---|---|
| `docker-compose.yml` | Development: source is bind-mounted, hot reload on | web 3101, api 8001, db 5435 |
| `docker-compose.test.yml` | Disposable browser-test stack, deleted by `scripts/e2e.sh` | web 3002, api 8002, db 5436 |
| `docker-compose.prod.yml` | Production-shaped: images, no source mounts, TLS at Caddy | 80/443 only |
| `docker-compose.perf.yml` | Isolated performance runs | separate project |

Operational commands:

```bash
make up                 # development stack
make down               # stop it, keep volumes
make prod-config        # validate the production composition resolves
make prod-build         # build production images
make prod-migrate       # explicit migration step (never on container start)
make prod-up            # start the production stack behind TLS
```

The stacks are separate files on purpose — the production composition never inherits
a development override, and no development container is published in production.

## 10. Database and migrations

PostgreSQL 16, SQLAlchemy models, Alembic migrations. The schema head is resolved
without importing the application by `apps/api/tools/schema_revision.py`.

```bash
make migrate             # alembic upgrade head on the development database
make migrate-check       # fail when models and migrations disagree (alembic check)
```

Creating a migration:

```bash
cd apps/api
.venv/bin/python -m alembic revision --autogenerate -m "describe the change"
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m alembic check     # must report no new operations
```

Guards worth knowing before you point Alembic anywhere:

* `apps/api/app/database/migration_guard.py` refuses to migrate the **reference V1**
  database and PostgreSQL system databases.
* With `ENVIRONMENT=production`, `MIGRATION_CONFIRM` must equal the database name in
  `DATABASE_URL`; otherwise the migration refuses to run.
* The pytest suite builds its schema from the models (`create_all`) and **must not**
  run against a migrated database: several migrations install triggers that refuse
  the fixture's row deletes. CI therefore migrates a separate database
  (`school_portal_migration_check`) and runs tests on `school_portal_test_v2`.
* The test fixture database lives on **5434** and refuses any other URL pattern.
  It is disposable and holds no application data.

## 11. Seed and synthetic data

The development stack seeds on API start when `SEED_DEMO_DATA=true` (the default
outside production):

* roles and permissions, always;
* a synthetic cohort — students, admission episodes, programme offerings, course
  sections, timetables, buildings/rooms/beds, housing assignments, immigration
  profiles, documents, announcements, support tickets;
* four demonstration accounts: `admin@`, `management@`, `teacher@` and
  `student@school.portal`, with the password in `DEMO_PASSWORD`.

Production refuses demonstration seeding, and `SEED_DEMO_DATA` must stay off there.

To rotate the demonstration accounts away from the shared password (the same
admin-assisted reset path the office uses), with the stack running:

```bash
python3 scripts/demo_accounts.py           # rotate and verify
python3 scripts/demo_accounts.py --show    # print the recorded passwords
```

Results are written to `.demo-credentials.json` (mode 0600, git-ignored). The login
page's development chips submit `NEXT_PUBLIC_DEMO_PASSWORD` (or the seed default when
that variable is unset). Rotation changes the accounts' passwords, so after rotating,
sign in with the recorded credentials (`scripts/demo_accounts.py --show`) or restart
the web container with `NEXT_PUBLIC_DEMO_PASSWORD` set to the rotated value.

There is no production data-import path in this repository beyond the documented CSV
importers and the admission migration console; the institutional migration is a
separate, rehearsed procedure — see [`docs/data-migration.md`](docs/data-migration.md).

## 12. Testing and verification

Fast gates:

```bash
make typecheck      # tsc --noEmit
make lint           # next lint
make i18n           # five-locale parity, dynamic keys, error codes
make migrate-check  # models vs migrations
make check          # typecheck + i18n + migrate-check
```

API suite (needs PostgreSQL on **5434**, database `school_portal_test_v2`; the
fixture creates and drops its own schema, so any empty Postgres with that name works):

```bash
docker run -d --name school-portal-test-db -e POSTGRES_DB=school_portal_test_v2 \
  -e POSTGRES_USER=portal -e POSTGRES_PASSWORD=portal -p 127.0.0.1:5434:5432 postgres:16-alpine

make test-api
# or: cd apps/api && .venv/bin/python -m pytest -q
cd apps/api && .venv/bin/python -m ruff check app tests tools
```

Browser suite (builds its own disposable stack on 5436/8002/3002 and tears it down,
including volumes):

```bash
./scripts/e2e.sh                        # every spec
./scripts/e2e.sh e2e/smoke.spec.ts      # one spec
```

Localisation routes and RTL against a production build:

```bash
cd apps/web && pnpm check:locales
```

Fresh-database migration check (never against an existing database):

```bash
docker run --rm -d --name mig-check -e POSTGRES_DB=mig -e POSTGRES_USER=portal \
  -e POSTGRES_PASSWORD=portal -p 127.0.0.1:5499:5432 postgres:16-alpine
cd apps/api && DATABASE_URL=postgresql://portal:portal@localhost:5499/mig \
  .venv/bin/python -m alembic upgrade head
cd apps/api && DATABASE_URL=postgresql://portal:portal@localhost:5499/mig \
  .venv/bin/python -m alembic check
docker rm -f mig-check
```

CI (`.github/workflows/ci.yml`) runs seven jobs on every push: change detection,
backend (lint + migration from zero + parity + full suite), OpenAPI contract,
frontend (types, lint, i18n, build, five locales + RTL), production images and
composition, security advisories, and the isolated browser suite.
`release.yml` builds and publishes immutable images and a release manifest on a `v*`
tag; it does not deploy.

## 13. Document storage and malware scanning

* Metadata lives in PostgreSQL (`documents`), bytes in the configured store.
* `STORAGE_BACKEND=local` writes under `STORAGE_LOCAL_ROOT` (a Docker volume in the
  production composition); `STORAGE_BACKEND=s3` targets any S3-compatible bucket.
* Uploads are validated by content type and size before storage.
* **Every upload is scanned.** With `MALWARE_SCANNER=clamav` the API streams the file
  to clamd. If the scanner cannot be reached, the upload is **refused** — an unscanned
  document is never stored. `dev-clean` is a development/test stub that reports every
  file clean; it must never be used institutionally.
* A rejected upload leaves no document row and no stored object. Infected uploads are
  audited and refused with `MALWARE_DETECTED`.
* Downloads are authorized per document and per role; students see their own.
  Replacement requires a reason, and review decisions are recorded.

Configuration and the full scanning rationale are in
[`docs/deployment-v3.md`](docs/deployment-v3.md) §5 and
[`docs/v3-phase-10-stabilization-and-release-hardening-report.md`](docs/v3-phase-10-stabilization-and-release-hardening-report.md) §F.

## 14. Backup and restore

Both scripts operate on a deployed (production-shaped) stack and always write outside
the database volume.

```bash
# Backup: database dump + document store + SHA-256 manifest
COMPOSE_PROJECT=sycumain-v3-prod COMPOSE_FILE=docker-compose.prod.yml \
  COMPOSE_ENV_FILE=.env.production ./scripts/backup.sh

# Verify a backup by restoring it into a scratch database (default, safe)
COMPOSE_PROJECT=sycumain-v3-prod COMPOSE_FILE=docker-compose.prod.yml \
  COMPOSE_ENV_FILE=.env.production ./scripts/restore.sh latest
```

`restore.sh latest` proves three things before you rely on the backup: the schema
restores, the recorded row counts survive, and every document's bytes exist with a
matching checksum.

Replacing live data is deliberately harder:

```bash
./scripts/restore.sh latest --live --with-storage   # prompts for the database name
```

There is no way to reach live data without typing the database name. Recovery order,
schema-revision preconditions and what a rollback must not cross are documented in
[`docs/deployment-v3.md`](docs/deployment-v3.md) §8.

## 15. Operational safeguards

* **Origin guard** — every unsafe request is checked against the configured trusted
  origins; a cross-site request is refused with `CSRF_ORIGIN_REJECTED`.
* **Session security** — `HttpOnly` session cookies, server-side session records,
  revocation of other sessions, revocation on deactivation and on password reset.
* **Forced password change** — a provisioned or reset account cannot use the portal
  until the password is changed.
* **Audit immutability** — `audit_logs` is append-only: `UPDATE`/`DELETE`/`TRUNCATE`
  are refused by a database trigger (verified against the running database), and
  non-owner roles have their write privileges revoked. Supported operations record
  before/after values.
* **Immigration provenance** — official values only change through an authorised
  update or an approved change request; students cannot write them directly.
* **Migration guards** — the reference V1 database and system databases are refused;
  production requires `MIGRATION_CONFIRM`; production never migrates on container
  start.
* **Upload fail-closed** — no scanner, no upload.
* **Rate limiting** — sign-in, activation and password-reset endpoints are rate
  limited per IP and per account, with generic responses that do not disclose whether
  an account exists.
* **No secrets in the repository** — CI fails on committed env files; the web image is
  built without `.env` or `.git`.

## 16. Known limitations and outstanding requirements

1. **No institutional data has been migrated.** The portal has only run on synthetic
   data. The migration rehearsal is the owner's next step and is documented separately.
2. **No production deployment has occurred.** TLS, DNS, host hardening, backups on
   institutional storage and monitoring are unexercised in the real environment.
3. **Malware scanning in production needs a real clamd.** Local runs use the
   `dev-clean` stub or a local ClamAV instance; the institutional clamd endpoint must
   be configured and tested before go-live.
4. **Password reset delivery is not wired to a mail provider.** `PASSWORD_RESET_DELIVERY`
   is `disabled` by default; admin-assisted reset and activation links are the
   supported paths today.
5. **Six frontend dependency advisories remain** (3 high, 3 moderate, none critical),
   all transitive under Next.js/Tailwind. CI blocks on critical only. The coordinated
   Next.js upgrade is the fix.
6. **Backend dependency auditing is advisory**, because `pyproject.toml` uses
   lower-bound ranges and there is no lockfile.
7. **Branch protection is not configured** on `main`, so CI results are not enforced
   as a merge requirement.
8. **`alembic upgrade head --sql` (offline mode) is broken** at an older revision;
   online migrations are unaffected and are what CI and the deployment use.
9. **Housing assignment takes an account id** while most other endpoints take a
   student record id. The interface handles this; API clients must know it.
10. **Staging is not a separate composition.** A staging environment is a second
    deployment of the production composition with its own project name, env file and
    database — see [§17](#17-development-staging-and-production).
11. **Accessibility is a practical WCAG 2.2 AA audit**, not a conformance
    certification. Keyboard paths, focus order, names, contrast samples, RTL and 200 %
    text scaling are covered by tests.

## 17. Development, staging and production

| | Development | Staging / rehearsal | Production |
|---|---|---|---|
| Composition | `docker-compose.yml` | `docker-compose.prod.yml` | `docker-compose.prod.yml` |
| Source | bind-mounted, hot reload | baked image | baked image |
| Database | container on 5435 | dedicated database on the staging host | dedicated database, restricted app role |
| Seed data | synthetic demo data on start | synthetic or rehearsed copy | **none** |
| Migrations | on container start | explicit `make prod-migrate` | explicit, after a verified backup |
| TLS | none | local CA or real certificate | real certificate via ACME |
| API exposure | published on 8001 | internal only | internal only, behind Caddy |
| `MIGRATION_CONFIRM` | not required | required | required |
| Purpose | feature work | rehearsal and acceptance | institutional operation |

A staging deployment is *the production composition with different values*: separate
project name, `.env.production` file and database, on a host that is not production.
Nothing in the repository turns a development stack into a production one, and no
production path seeds demonstration data.

---

## Documentation map

A Chinese documentation index with per-document translation status is at
[`docs/README.zh.md`](docs/README.zh.md). Documents marked *(中文)* have a complete
Simplified Chinese translation alongside the English original.

| Document | Contents |
|---|---|
| [`docs/v3-full-system-functionality-and-usability-verification.md`](docs/v3-full-system-functionality-and-usability-verification.md) | This phase's verification: what was exercised, what passed, what was fixed, and the readiness verdict — [中文](docs/v3-full-system-functionality-and-usability-verification.zh.md) |
| [`docs/deployment-v3.md`](docs/deployment-v3.md) | Topology, release procedure, secrets, uploads, backup/restore, rollback — [中文](docs/deployment-v3.zh.md) |
| [`docs/data-migration.md`](docs/data-migration.md) | Legacy data migration and the admission migration console — [中文](docs/data-migration.zh.md) |
| [`docs/v3-ci-cd-setup-and-release-workflow.md`](docs/v3-ci-cd-setup-and-release-workflow.md) | CI jobs, release artifacts, why CD is deferred |
| [`docs/v3-ci-completion-report.md`](docs/v3-ci-completion-report.md) | CI verification evidence, job by job |
| [`docs/v3-phase-10-stabilization-and-release-hardening-report.md`](docs/v3-phase-10-stabilization-and-release-hardening-report.md) | Audit integrity, performance, migration safety, scanning |
| [`docs/scu-timetable-implementation-plan.md`](docs/scu-timetable-implementation-plan.md) | Timetable model and reconciliation |
| [`docs/scu-academic-admission-architecture.md`](docs/scu-academic-admission-architecture.md) | Admission episodes, placements and verification |
| [`docs/production-readiness-certification-v3.md`](docs/production-readiness-certification-v3.md) | Performance, security and accessibility certification (pre-CI phase) — [中文](docs/production-readiness-certification-v3.zh.md) |
| [`docs/functional-certification-v3.md`](docs/functional-certification-v3.md) | Module and role certification (Phase 6) — [中文](docs/functional-certification-v3.zh.md) |
| [`docs/roadmap.md`](docs/roadmap.md) | Remaining development roadmap — [中文](docs/roadmap.zh.md) |
