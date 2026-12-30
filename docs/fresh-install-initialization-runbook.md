# Fresh installation initialization runbook

**Audience:** the administrator who installs SYCUMAIN V3 on the small server.
**Goal:** a running, safe, empty institutional installation. No demo data.
**Companion:** `docs/deployment-v3.md` describes the stack itself; this document
covers only what is created and in what order.

Every command below was read from the repository (`Makefile`,
`docker-compose.prod.yml`, `app/cli.py`, `docs/deployment-v3.md`). Nothing here
was executed against a production host in this audit.

---

## 0. Before you start

Prepare:

- server facts: OS, Docker Engine and Compose versions, CPU, RAM, disk, time zone;
- DNS name and a TLS certificate path (Caddy in the composition terminates TLS);
- `DEPLOY_*` values only if you use the release workflow;
- a backup target outside the server;
- the approved administrator email address.

Decide in writing: **this installation is institutional, so it must contain no
demonstration data.**

---

## 1. Create the environment file

```bash
cp .env.production.example .env.production
chmod 600 .env.production
```

Fill at least:

- `POSTGRES_*` credentials (generated, not chosen by hand);
- `SECRET_KEY` — at least 32 random characters, unique;
- `APP_ORIGIN` and the activation link base, both `https`;
- `ENVIRONMENT=production`;
- `STORAGE_BACKEND=local` with an explicit persistent `STORAGE_LOCAL_ROOT`
  (the production composition mounts the `documents` volume);
- `MALWARE_SCANNER=clamav`, `CLAMAV_HOST=clamav`, `CLAMAV_PORT=3310`;
- `EMAIL_ENABLED=true` and SMTP values if activation or reset mail will be sent;
- `PASSWORD_RESET_DELIVERY=disabled` or `smtp`;
- `ACTIVATION_RETURN_LINK=false`.

Leave `SEED_DEMO_DATA` unset or `false`. The production validator rejects
`true`; the default in production is already "do not seed".

---

## 2. Validate the composition

```bash
make prod-config      # the composition resolves
make prod-preflight   # image refs, subnet, ports, required files
```

Preflight must pass. If it refuses, fix the cause; do not bypass it.

---

## 3. Pull images, never build

```bash
make prod-images      # shows the exact references that will run
make prod-pull
```

`make prod-pull` uses the pinned release tag. Building on the server is not the
supported path.

---

## 4. Create the database and the constrained role

The database container creates the database on first start. The application
must not connect as the owner.

```bash
make prod-provision
```

This runs `scripts/provision-db-roles.sh` in the one-shot `provision-roles`
container. It creates the constrained application role and its grants.

Verify: the API role can read and write its tables but cannot create a schema or
a role. The audit-grant check is `scripts/verify-audit-grants.sh`.

---

## 5. Apply the schema

```bash
make prod-migrate
```

This runs `alembic upgrade head` once, in the `migrate` container
(`--profile tools run --rm migrate`). It is never run on API container start.

What the schema step also creates:

- roles and permissions are **not** seeded here; they are reconciled when the
  API starts (step 7);
- the reference timetable formats and slots are created by the reference
  migration `a7b8c9d0e1f2`;
- no academic period, program, course, room, section, student or staff row is
  created.

Check the head that the running API reports:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  exec api python -m alembic current
```

Confirm it equals the head revision in `apps/api/alembic/versions/`.
(`make migrate-check` compares models to migrations, but it runs against the
development composition, so it is not the production head check.)

---

## 6. Start the stack

```bash
make prod-up
```

Wait for health:

- `postgres` healthy;
- `clamav` healthy (signature download needs outbound 443 to
  `database.clamav.net`; the first start is slower);
- `api` healthy: `/api/v1/health`, `/api/v1/health/ready` returns
  `{database: ok, storage: ok}`;
- `web` and `caddy` up.

If the API waits forever on `clamav`, read `docker compose logs clamav`. Uploads
will be refused (503) while the scanner is unavailable — this is intended.

---

## 7. Confirm the empty state

The API startup already ran and reconciled roles/permissions. It did **not**
create demo data, because `ENVIRONMENT=production`.

Verify on the running system:

| Check | Expected |
|---|---|
| Roles present | ADMIN, MANAGEMENT, TEACHER, STUDENT, plus any defined role |
| Users present | 0 |
| Students present | 0 |
| Academic periods | 0 |
| Programs, courses, classrooms, sections | 0 |
| Housing buildings | 0 |
| Documents | 0 |
| Storage root | exists and is writable, empty |
| Demo identities (`admin@school.portal`, `STU-001`, `STU-101…`, `[DEMO]`) | none |

If any demo identity exists, stop. The database was seeded or restored from a
development copy. Do not continue with that database.

---

## 8. Create the first administrator

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  exec api python -m app.cli bootstrap-admin --email admin@your-domain
```

Or set `BOOTSTRAP_ADMIN_EMAIL` and omit `--email`.

The command:

- refuses when an administrator already exists (unless `--force`);
- creates the ADMIN account with a **temporary password shown once**;
- forces a password change at first sign-in.

Record who received the password and when it was changed. Do not put it in a
ticket, a chat or a document.

Sign in once and complete the password change. Then confirm the audit log has
the account creation and the sign-in entries.

---

## 9. Establish the institutional baseline (explicit, in order)

Nothing below is automatic. Use an ADMIN or MANAGEMENT account.

1. **Academic periods.** Create the four agreed intakes with approved dates, or:
   `POST /api/v1/academics/intakes/plan` with explicit specs.
   2025 Fall, 2026 Spring and 2026 Fall may be `ACTIVE` if their start date has
   passed; 2027 Spring must be `PLANNED` (a future period cannot be ACTIVE).
2. **Majors, then programs.** `POST /api/v1/academics/majors`, then
   `POST /api/v1/academics/programs`.
3. **Program offerings per intake** for each program that will admit students.
4. **Classrooms** (`POST /api/v1/academics/classrooms`).
5. **Staff and teacher accounts** (`POST /api/v1/users/`) with
   `staff_id`, `department`, `title` and the correct role. Each account gets a
   temporary password shown once.
6. **Timetable source**, if it will be used:
   `POST /api/v1/academics/imports/preview` → review the staged batch → map
   source semesters to period codes and source offerings to programs →
   `…/{batch}/apply`. Held rows stay held; never guess a mapping.
7. **Sections, section-offering links, teacher assignments** for anything not
   produced by the timetable import.
8. **Calendar** (term vacations, public holidays) for the current and next term.

Do not import students before step 1–5 are complete: a student cannot be
placed without a period, an offering and a program.

---

## 10. First backup and restore proof

```bash
make backup
make restore-verify
```

`make restore-verify` restores the latest dump into a scratch database and
checks it. Record the result, the dump size and the restore duration. A backup
that has never been restored is not a backup.

Schedule `make backup` (or `scripts/backup.sh`) with the institution's retention
policy. Test the restore again after the first cohort.

---

## 11. Document storage and scanner initialization

1. Confirm the `documents` volume exists and is mounted at the API's storage
   root. A container restart must not lose files.
2. Upload one synthetic PDF as ADMIN against no student.
   Expected: `201`, `scan_status = CLEAN`.
3. Stop the `clamav` service and upload again.
   Expected: `503`, no file written, no document row created.
4. Start `clamav` again and confirm uploads recover.
5. Delete the synthetic document through the normal UI action (if offered) or
   leave it clearly marked for removal; do not delete rows by hand.

If S3 storage is used instead, the same checks apply and the bucket must be
private.

---

## 12. Handover checklist

- [ ] `make prod-config`, `prod-preflight`, `prod-pull`, `prod-migrate`, `prod-up` all succeeded.
- [ ] `/ready` returns database and storage ok.
- [ ] Zero demo identities; zero users except the administrator.
- [ ] One administrator, password changed, temporary password destroyed.
- [ ] Four periods exist; 2027 Spring is `PLANNED`.
- [ ] Reference data for the pilot programs exists.
- [ ] ClamAV healthy; clean upload 201, scanner-down upload 503.
- [ ] Backup taken and restore verified.
- [ ] Audit log contains startup, admin creation, sign-in and the upload test.
- [ ] No student, immigration or document data imported yet.
