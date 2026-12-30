# V3 Local Deployment Runbook

**Date:** 2026-12-09
**Audience:** The operator who installs and maintains SYCUMAIN V3 on the
university's own server.
**State:** Partly verified. The stack was built, migrated, bootstrapped, served,
backed up and restored on this machine on 2026-12-09. **Two steps in the current
documented order fail** (see §2.4 and the audit, B2/B3). Do not use this runbook
for the production install until B1–B4 are fixed.

Commands assume the release is unpacked at `/opt/sycumain` and the environment
file is `/opt/sycumain/.env.production`.

---

## 0. Before you start

| Check | Command | Expected |
|---|---|---|
| Docker is present | `docker version` | client and server 27+ |
| Compose v2 | `docker compose version` | v2.24 or later |
| Disk | `df -h /var/lib/docker` | at least 20 GB free |
| RAM | `free -g` | 8 GB recommended |
| Network | `curl -I https://ghcr.io` | 200/401, not a timeout |
| The subnet is free | `docker network ls` and inspect each bridge | `172.31.240.0/24` is **not** in use |

If `172.31.240.0/24` is already in use on the host, set
`PROD_NETWORK_SUBNET` in `.env.production` to a free range **and** keep
`--forwarded-allow-ips` consistent, because the API trusts forwarded headers
from exactly that range. This collision was observed on the development machine
and stopped `up` with *“Pool overlaps with other one on this address space”*.

---

## 1. First installation

### 1.1 Create the environment file

```bash
cd /opt/sycumain
cp .env.production.example .env.production
chmod 600 .env.production
```

Fill in every `REPLACE_ME` value. Generate secrets:

```bash
openssl rand -hex 32      # SECRET_KEY
openssl rand -hex 24      # POSTGRES_PASSWORD, POSTGRES_APP_PASSWORD
```

Rules the application enforces at startup:

* `SECRET_KEY` at least 32 unique characters;
* database credentials are not `portal:portal`;
* `APP_ORIGIN` and `SITE_ADDRESS` are real and `APP_ORIGIN` is `https://`;
* `SEED_DEMO_DATA=false`, `DEBUG=false`;
* `PASSWORD_RESET_DELIVERY=disabled` (or `smtp`);
* `MALWARE_SCANNER=clamav` (not `dev-clean`, not `disabled` if uploads matter);
* `POSTGRES_APP_USER` different from `POSTGRES_USER`.

A bad value stops the API with a list of problems. That is intended.

### 1.2 Validate the composition

```bash
make prod-preflight    # or: ./scripts/preflight-prod.sh .env.production
```

This refuses an unsafe start: a missing `IMAGE_TAG`, a leftover `build:` stanza,
a subnet that overlaps an existing Docker network, or a busy host port. It
prints the exact image references the stack will run. Verified 2026-12-09: a
conflicting `172.31.240.0/24` is rejected; a free range passes. **[V]**

### 1.3 Pull the release images

```bash
make prod-images       # what will run, for the record
docker login ghcr.io    # a token with read:packages
docker compose --env-file .env.production -f docker-compose.prod.yml pull
```

Production never builds. The API, web and migration images come from the GitHub
release workflow, selected by `IMAGE_TAG`; PostgreSQL, ClamAV and Caddy keep
their own pinned images. The web bundle was built with the release's
`APP_ORIGIN`, so a wrong origin cannot be fixed on this host — publish a new
release instead.

`IMAGE_TAG` is required. With it unset the composition refuses to resolve:
`required variable IMAGE_TAG is missing a value`. **[V]**

### 1.4 Start the database

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml up -d postgres
```

Wait for `healthy`:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml ps
```

### 1.5 Migrate, then create the application role

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  --profile tools run --rm migrate

docker compose --env-file .env.production -f docker-compose.prod.yml \
  --profile tools run --rm provision-roles
```

`provision-roles` connects to `postgres:5432` over TCP (no local socket), then
verifies the role it created. It must print:

```
OK: 'sycumain_app' can read and append audit history, and cannot alter it.
```

A non-zero exit means the role is not constrained; do not start the API. **[V]**

The migration refuses to run without `MIGRATION_CONFIRM`; the compose file sets
it from `POSTGRES_DB`. Do not override it to an inferred value.

### 1.6 Start the stack

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml up -d
```

ClamAV downloads signatures on first start. The API waits for it to be healthy
(`start_period: 300s`), so the first start can take several minutes. Watch:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml logs -f clamav api
```

### 1.7 Verify

```bash
curl -fsS https://<APP_ORIGIN_HOST>/health      # process alive
curl -fsS https://<APP_ORIGIN_HOST>/ready       # database + storage usable
curl -fsS -o /dev/null -w '%{http_code}\n' https://<APP_ORIGIN_HOST>/en/login
```

`/ready` must print `{"status":"ok","database":"ok","storage":"ok"}`.
Verified on 2026-12-09. **[V]**

### 1.8 Create the first administrator

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  exec api python -m app.cli bootstrap-admin --email registrar@example.edu
```

The password is printed once and must be replaced at first sign-in. The API must
have started at least once, otherwise the role catalogue does not exist yet and
the command reports `Unknown role(s): ADMIN`. **[V]** (worked on a running stack)

Then sign in and change the password.

---

## 2. Routine operations

### 2.1 Start, stop, restart

```bash
# stop, keep everything
docker compose --env-file .env.production -f docker-compose.prod.yml stop

# start again
docker compose --env-file .env.production -f docker-compose.prod.yml start

# restart one service
docker compose --env-file .env.production -f docker-compose.prod.yml restart api
```

Never run `down -v` on the deployment. It deletes `pgdata` and `documents`.

### 2.2 Status and health

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml ps
docker compose --env-file .env.production -f docker-compose.prod.yml logs --tail=200 api
```

### 2.3 Logs and request IDs

Logs are JSON. Find one request across the API log:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml logs api \
  | grep '<request-id-from-the-user-report>'
```

Each line carries `request_id`, `method`, `path`, `status_code`, `duration_ms`
and the real client IP (Caddy forwards it). **[V]**

### 2.4 Backup before anything risky

```bash
COMPOSE_PROJECT=sycumain-v3-prod COMPOSE_FILE=docker-compose.prod.yml \
COMPOSE_ENV_FILE=.env.production BACKUP_DIR=/backup/sycumain make backup
```

Then verify it. See `docs/v3-production-backup-and-recovery-runbook.md`.
**A backup you have not restored is not a backup.**

---

## 3. Upgrade

### 3.1 Prepare

1. Read the release notes and `release-manifest.json` (`schema_expected_head`).
2. Compare it with the database revision:
   ```bash
   docker compose --env-file .env.production -f docker-compose.prod.yml \
     --profile tools run --rm migrate python -m alembic current
   ```
3. Take a backup and verify it.

### 3.2 Apply

```bash
# 1. select the release and pull it (no build on this host)
#    edit IMAGE_TAG in .env.production, keep the previous value recorded
docker compose --env-file .env.production -f docker-compose.prod.yml pull

# 2. database first (explicit, guarded)
docker compose --env-file .env.production -f docker-compose.prod.yml \
  --profile tools run --rm migrate

# 3. re-apply grants to any table the migration created
docker compose --env-file .env.production -f docker-compose.prod.yml \
  --profile tools run --rm provision-roles

# 4. replace the running containers
docker compose --env-file .env.production -f docker-compose.prod.yml up -d

# 5. verify
curl -fsS https://<host>/ready
```

This order was completed end to end on a disposable stack on 2026-12-10: pull,
migrate (32 revisions), provision, `up`, upgrade to a second tag, rollback by
digest. **[V]** `docs/v3-release-blocker-remediation-and-rehearsal.md` §5.

### 3.3 If the upgrade fails

* **Migration failed:** the database is unchanged or partly changed. Do not start
  the new API. Restore the verified backup, or fix forward with a new revision.
  Report the exact error; do not retry blindly.
* **API unhealthy after `up`:** the old containers are gone. Restore the previous
  source and run `up -d` again, then restore the backup if the schema moved.
* **Web healthy, API not:** check `docker compose logs api`; the usual causes are
  a rejected production setting, a wrong `DATABASE_URL`, or an unreachable
  scanner.

---

## 4. Rollback

### 4.1 Images only (preferred)

Valid **only** when the database revision equals the revision the older images
expect (`schema_expected_head` in that release's `release-manifest.json`).

```bash
# option A: name the previous version
#   edit IMAGE_TAG in .env.production back to the previous version
docker compose --env-file .env.production -f docker-compose.prod.yml pull
docker compose --env-file .env.production -f docker-compose.prod.yml up -d

# option B: pin the exact digests from the manifest, immune to tag changes
#   API_IMAGE=ghcr.io/ezra5566/sycumain_v3-api@sha256:...
#   WEB_IMAGE=ghcr.io/ezra5566/sycumain_v3-web@sha256:...
```

Then `curl -fsS https://<host>/ready` and check the revision did not change:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml \
  --profile tools run --rm migrate python -m alembic current
```

Do not run `alembic` during a rollback. Verified 2026-12-10 with option B: the
running API image became exactly the pinned digest, `/ready` stayed 200, the
revision stayed `f3b7c2d9e6a1` and no document was lost. **[V]**

### 4.2 Data rollback (last resort)

Follow `docs/v3-production-backup-and-recovery-runbook.md` §5. It replaces the
database and the documents together and stops the API first.

### 4.3 What not to do

* Do not run `alembic downgrade` on institutional data. Several revisions refuse
  it on purpose.
* Do not restore a database without the matching document archive.
* Do not delete a volume to “clean it up”.

---

## 5. Common failures

| Symptom | Likely cause | Action |
|---|---|---|
| `up` fails with “Pool overlaps” | fixed subnet in use | `make prod-preflight` names the conflicting network; set `PROD_NETWORK_SUBNET` to a free range |
| Caddy not reachable on a non-443 port | old mapping defect | fixed: host `HTTPS_PORT` maps to container 443 |
| API exits at start with a list of problems | production validator | fix `.env.production`; the message names each item |
| API healthy, portal shows API errors | `APP_ORIGIN` wrong at build time | rebuild the web image with the right origin |
| Uploads return 503 | scanner unavailable | `docker compose logs clamav`; check its health |
| `migrate` refuses | `MIGRATION_CONFIRM` empty | leave the compose value in place |
| `provision-roles` privilege check fails | role grants wrong | do not start the API; re-run `provision-roles` and read the failing line |
| Disk filling up | log growth | rotation is built in (5 x 10 MB); check `LOG_MAX_SIZE`/`LOG_MAX_FILES` |
| `required variable IMAGE_TAG is missing a value` | release not selected | set `IMAGE_TAG` to a published version |
| Slow first page after a deploy | Next.js cold start | expected once; not a fault |

---

## 6. Weekly and monthly checks

| Interval | Check |
|---|---|
| Daily | `/ready` 200; last backup exists and is newer than 26 h |
| Weekly | disk use; container restart counts; ClamAV `daily.cld` date; error log review |
| Monthly | restore the latest backup into a scratch database and verify; review failed sign-ins; patch the host |
| Every release | backup + verify; migration; role grants; `/ready`; five locale pages |

---

## 7. Record of the 2026-12-09 rehearsal

| Step | Result |
|---|---|
| Composition resolves | pass |
| Both images build from HEAD | pass (API 848 MB, web 515 MB) |
| `migrate` from empty | 32 revisions → `f3b7c2d9e6a1` |
| `provision-roles` | **fail** as written; pass with `PGHOST=postgres` |
| `up -d` all healthy | pass |
| `/health`, `/ready`, five locales | pass |
| Bootstrap admin, login, `/auth/me` | pass |
| Backup and restore verification | pass |
| Teardown | complete; development stack untouched |

## 8. Record of the 2026-12-10 release-image rehearsal

Stack: `sycumain-v3-rc2`, subnet `172.31.252.0/24`, ports 8081/8443, a local
registry standing in for GHCR. All volumes, the network and the registry were
removed afterwards.

| Step | Result |
|---|---|
| Image hygiene | `/app/var` absent from the API image; 0 PDFs; fresh `documents` volume = 0 files |
| Pull by tag | API and web pulled from the registry; running image ID equals the pushed digest |
| `migrate` from empty | 32 revisions → `f3b7c2d9e6a1` |
| `provision-roles` | 11 privilege checks pass |
| `up -d` | all healthy; only Caddy publishes ports |
| `/health`, `/ready`, headers, redirect | 200/200; 301 HTTP→HTTPS on the non-default port |
| Locales and RTL | en, zh, fr, ar, ru = 200; `dir="rtl"` on `/ar` |
| Admin, login, `/auth/me` | pass; `HttpOnly; Secure` cookie |
| Malware scanning | clean PDF `CLEAN`; EICAR-in-PDF rejected `422`; nothing stored |
| Persistence | `down`/`up`: counts, revision and document checksum unchanged |
| Backup and verify | 252,996-byte dump; 64 tables; 2 documents; 0 missing; 0 checksum failures |
| Upgrade and rollback | `3.1.1-rc2` then digest-pinned `3.1.0-rc1`; revision unchanged; no data loss |
| Teardown | complete; development stack healthy; V1 untouched |

Full evidence, digests and limitations: `docs/v3-release-blocker-remediation-and-rehearsal.md`.

Duration: about 40 minutes, including builds. No university hardware was used.
