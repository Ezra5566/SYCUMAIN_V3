# SYCUMAIN V3 (Management) — Coolify deployment

Target: internal Ubuntu server `10.26.1.2`, Coolify project `sycu-management`
with isolated environments `staging` and `production`. A single Ubuntu host
with ~20 cores / ~30 GiB RAM runs both environments.

Files added for this deployment:

| File | Purpose |
|---|---|
| `docker-compose.coolify.yml` | Staging Compose definition with fixed host bind mounts at `/srv/sycu/management/staging/{postgres,uploads}` (Coolify rejects `${...}` in volume sources). |
| `docker-compose.coolify.prod.yml` | Production Compose definition with fixed host bind mounts at `/srv/sycu/management/prod/{postgres,uploads}`. |
| `infra/docker/Dockerfile.api` | Multi-stage API image, non-root UID/GID `10001:10001`, ECR base image, no migration/seed on start. |
| `infra/docker/Dockerfile.web` | Multi-stage Next.js standalone image (existing stages updated to the ECR base), non-root UID/GID `1001:1001`. |
| `infra/docker/Dockerfile.postgres` | Adds role-provisioning scripts to `postgres:15-alpine` for the one-shot `provision-roles` service. |
| `deploy/coolify/prod.env.example` | Production env template (no real secrets). |
| `deploy/coolify/staging.env.example` | Staging env template (no real secrets). |
| `scripts/coolify-backup.sh` | Backs up the database and the host uploads bind mount to `/srv/sycu/backups/management/<env>`. |

---

## 1. Audit summary

### Container paths, users and ports

| Service | Image | Container port | Runtime UID:GID | Persistent mount (container path) |
|---|---|---|---|---|
| `web` (Next.js) | built from `infra/docker/Dockerfile.web` (`node:24-alpine` ECR base) | `3000` internal only | `1001:1001` (`nextjs:nodejs`) | none |
| `api` (FastAPI/uvicorn) | built from `infra/docker/Dockerfile.api` (`python:3.11-slim` ECR base) | `8001` internal only | `10001:10001` (`sycumain`) | **`/app/var/storage`** ← host `uploads` |
| `postgres` | `public.ecr.aws/docker/library/postgres:15-alpine` | `5432` internal only | `70:70` (image default `postgres`) | **`/var/lib/postgresql/data`** ← host `postgres` |
| `clamav` | `${CLAMAV_IMAGE:-clamav/clamav@sha256:cc5dfc...}` | `3310` internal only | image default | named volumes `clamav_db`, `clamav_run` (signatures only) |
| `migrate` | same image as `api` (one-shot) | none | `10001:10001` | none |
| `provision-roles` | `infra/docker/Dockerfile.postgres` (one-shot) | none | image default | none |

No service publishes a host `ports:` entry. UFW (`22`, `80`, `443`; Coolify UI
restricted to `10.26.0.0/16`) stays unchanged.

**Exact upload/export paths:**

- Container uploads (documents and photos): **`/app/var/storage`** (`STORAGE_LOCAL_ROOT`).
  The local storage backend writes objects under this root; it is the only
  writable application path.
- Host uploads mount: `/srv/sycu/management/staging/uploads` (staging) or
  `/srv/sycu/management/prod/uploads` (production).
  **Must be owned by `10001:10001`** (`chown -R 10001:10001 ...`), because the
  API container runs as UID/GID `10001` and is non-root.
- No application "exports" directory exists on disk: student/academic exports
  are generated in memory/streamed by the API (`MAX_EXPORT_ROWS` bound). The
  `/srv/sycu/archive` host path is not mounted by this stack; if long-term
  archives are written there, copy completed exports from the browser/API
  output or add a future mount deliberately.
- Database host path: `/srv/sycu/management/{staging,prod}/postgres` → `/var/lib/postgresql/data`.
  Owner **`70:70`**, mode `0700` (matches `postgres:15-alpine`).

### Health endpoints

| Endpoint | Meaning | Used by |
|---|---|---|
| `GET /api/v1/health` (also `GET /health`) | Process liveness only; no DB/storage dependency | API Dockerfile `HEALTHCHECK` |
| `GET /api/v1/ready` (also `GET /ready`) | Checks database (`SELECT 1`) and storage write probe; returns `503` when degraded | Compose `api` healthcheck, web `depends_on` |
| `GET /en/login` | Next.js server + router + message catalogues | Compose `web` healthcheck |
| Public `https://<domain>/api/v1/health`, `/health`, `/ready` | Same checks through the web container's rewrites | operator verification |

### Required environment variables (per environment)

| Variable | Notes |
|---|---|
| `COMPOSE_PROJECT_NAME` | `sycumain-staging` or `sycumain-prod`. Scopes containers, network, ClamAV volumes, image tags. |
| `APP_ORIGIN` | Public HTTPS origin, e.g. `https://management.example.edu`. Must start with `https://`. Build-time for web (`NEXT_PUBLIC_API_URL`) and runtime CORS/CSRF origin. |
| `POSTGRES_DB` | `sycumain_staging` or `sycumain_prod` (must match `MIGRATION_CONFIRM`, which Compose derives from it). |
| `POSTGRES_USER` | Owning role for migrations, e.g. `sycumain_owner`. |
| `POSTGRES_PASSWORD` | `openssl rand -hex 32`; unique per environment. |
| `POSTGRES_APP_USER` | Restricted runtime role, e.g. `sycumain_app`; must differ from `POSTGRES_USER`. |
| `POSTGRES_APP_PASSWORD` | `openssl rand -hex 32`; unique per environment. |
| `SECRET_KEY` | At least 32 characters, unique per environment. |
| `MALWARE_SCANNER` | `clamav` (default) or `disabled` (uploads fail closed with 503). `dev-clean`/`eicar-test` are refused in production. |
| `CLAMAV_IMAGE` | Override when Docker Hub is unavailable. |
| `CLAMAV_PLATFORM` | `linux/amd64` on the Ubuntu x86_64 server. |
| `BOOTSTRAP_ADMIN_EMAIL` | Optional default for the first-admin CLI command. |
| `PASSWORD_RESET_DELIVERY` | `disabled` (default) or `smtp`; `smtp` requires `EMAIL_ENABLED=true` and `SMTP_*`. |
| Optional | `LOG_LEVEL`, `SESSION_EXPIRE_MINUTES`, `MAX_UPLOAD_SIZE_MB`, `MAX_IMPORT_ROWS`, `MAX_IMPORT_SIZE_MB`, `MAX_EXPORT_ROWS`, `SMTP_*`, `EMAIL_*`. |

Host bind-mount paths are fixed in the Compose files: staging uses
`/srv/sycu/management/staging/{postgres,uploads}` and production uses
`/srv/sycu/management/prod/{postgres,uploads}`. Coolify rejects `${...}`
variables in Docker volume sources. `UPLOADS_PATH` is only needed as an
explicit environment variable when running `scripts/coolify-backup.sh`.

The API's own production validator (unchanged) also enforces: `ENVIRONMENT=production`,
`DEBUG=false`, `SEED_DEMO_DATA=false`, `ACTIVATION_RETURN_LINK=false`,
`ACTIVATION_LINK_BASE=https://...`, `CORS_ORIGINS` only `https://`,
`SESSION_COOKIE_SECURE=true`, and an explicit `STORAGE_LOCAL_ROOT`. Compose
sets all of these.

### Image registry constraints

| Image | Reference used | Note |
|---|---|---|
| PostgreSQL | `public.ecr.aws/docker/library/postgres:15-alpine` | Pre-verified ECR mirror; no Docker Hub pull. |
| Python API base | `public.ecr.aws/docker/library/python:3.11-slim` | ECR mirror. |
| Next.js web base | `public.ecr.aws/docker/library/node:24-alpine` | ECR mirror. |
| PostgreSQL admin | `public.ecr.aws/docker/library/postgres:15-alpine` | Same ECR image, plus copied scripts. |
| ClamAV | `clamav/clamav@sha256:cc5dfc...` | **No official ECR/ghcr mirror exists.** Override `CLAMAV_IMAGE`. Options on a Docker-Hub-blocked server: (a) pull through the server's registry mirror and retag: `docker pull <mirror>/clamav/clamav@sha256:... && docker tag ... clamav/clamav@sha256:...` (or set `CLAMAV_IMAGE=<mirror>/clamav/clamav:1.x`), or (b) run with `MALWARE_SCANNER=disabled` and set `CLAMAV_IMAGE` to a reachable copy; document uploads then return 503 until a scanner is provided, while student bulk imports work. |
| Redis | not used | Rate limiting and sessions are stored in PostgreSQL; no Redis service. |

No image in `Dockerfile*` or either `docker-compose.coolify*.yml` is a bare Docker Hub
base image except the overridable ClamAV service. Images are built on the
Coolify server (no GHCR publish required for this deployment path).

---

## 2. Pre-flight on the server (once per environment)

Run as root (or with sudo) on `10.26.1.2`:

```bash
# Host directories (already pre-mounted by the infrastructure team).
# Verify / create the compose reference directory:
mkdir -p /srv/sycu/management/{staging,prod}/compose
mkdir -p /srv/sycu/backups/management/{staging,prod}

# PostgreSQL data: owner 70:70, mode 0700 (postgres:15-alpine).
# Only needed if not already prepared:
install -d -m 0700 -o 70 -g 70 /srv/sycu/management/staging/postgres
install -d -m 0700 -o 70 -g 70 /srv/sycu/management/prod/postgres

# Uploads: owner 10001:10001 (API container runtime UID/GID).
install -d -m 0750 -o 10001 -g 10001 /srv/sycu/management/staging/uploads
install -d -m 0750 -o 10001 -g 10001 /srv/sycu/management/prod/uploads
```

Do not change host ownership of the existing postgres directories if they are
already `70:70 drwx------`. Confirm with `stat -c '%u:%g %a %n' <paths>`.

Pre-pull the base images once if the server cannot reach `public.ecr.aws`
directly (otherwise Coolify build pulls them):

```bash
docker pull public.ecr.aws/docker/library/postgres:15-alpine
docker pull public.ecr.aws/docker/library/python:3.11-slim
docker pull public.ecr.aws/docker/library/node:24-alpine
```

For ClamAV, pull via the available mirror and tag it exactly as the value of
`CLAMAV_IMAGE` (default `clamav/clamav@sha256:cc5dfc...`), or override
`CLAMAV_IMAGE` in the Coolify environment variables.

---

## 3. Coolify UI setup checklist

Create **two** Docker Compose resources under project `sycu-management` — one
in environment `staging`, one in `production` — pointing at the same repository.
Staging uses `docker-compose.coolify.yml`; production uses
`docker-compose.coolify.prod.yml`. Fill **Environment Variables** from the
matching template (`deploy/coolify/staging.env.example` / `prod.env.example`).

### Both environments — resource settings

| Coolify field | Value |
|---|---|
| Project / Environment | `sycu-management` / `staging` (or `production`) |
| Resource type | **Docker Compose** (from Git repository) |
| Repository | SYCUMAIN V3 (Management) repository |
| Branch | the deployment branch (e.g. `main` or `remediation/v3-release-blockers`, whichever is released) |
| Base Directory | `/` |
| Docker Compose Location | `/docker-compose.coolify.yml` (staging) or `/docker-compose.coolify.prod.yml` (production) |
| Compose file paths | `/docker-compose.coolify.yml` (staging) or `/docker-compose.coolify.prod.yml` (production) |
| Preserve repository during deployment | Not required (scripts are baked into `Dockerfile.postgres`; no repo file is bind-mounted at runtime) |
| Domains | Add domain: protocol **HTTPS**, service **`web`**, internal port **`3000`**, domain = staging/prod hostname. Do **not** add a domain, port or route for `api`, `postgres`, `clamav`, `migrate` or `provision-roles`. |
| Ports | No host port mappings are set. The domain forwards to `web:3000` inside the container only. |
| Healthcheck | Defined in Compose (`web`: `/en/login`; `api`: `/ready`; `postgres`: `pg_isready`; `clamav`: `clamdcheck.sh`). No separate Coolify healthcheck path is needed. For reference: web `GET /en/login`, API `GET /api/v1/ready` (or `/ready`). |
| Build | Coolify runs `docker compose build`/`up --build` locally on the server. Build context is `/`; Dockerfiles: `infra/docker/Dockerfile.api`, `infra/docker/Dockerfile.web` (target `production`), `infra/docker/Dockerfile.postgres`. |
| Connect To Predefined Network | Off (not needed: Coolify's proxy joins the resource network for the configured domain; internal services do not talk to other Coolify resources). |
| Pre-deployment command | Leave empty (schema migration is handled by the `migrate` service in Compose; a pre-deployment command runs in the *old* container's code and would be skipped on first deploy). |

### Environment variables (difference between the two resources)

**Staging** (paste/import from `deploy/coolify/staging.env.example`):

```
COMPOSE_PROJECT_NAME=sycumain-staging
APP_ORIGIN=https://management-staging.example.edu
POSTGRES_DB=sycumain_staging
POSTGRES_USER=sycumain_owner
POSTGRES_PASSWORD=<openssl rand -hex 32>
POSTGRES_APP_USER=sycumain_app
POSTGRES_APP_PASSWORD=<openssl rand -hex 32>
SECRET_KEY=<openssl rand -hex 32>
MALWARE_SCANNER=clamav
CLAMAV_IMAGE=<reachable image ref>
CLAMAV_PLATFORM=linux/amd64
```

**Production** (paste/import from `deploy/coolify/prod.env.example`):

```
COMPOSE_PROJECT_NAME=sycumain-prod
APP_ORIGIN=https://management.example.edu
POSTGRES_DB=sycumain_prod
POSTGRES_USER=sycumain_owner
POSTGRES_PASSWORD=<different openssl rand -hex 32>
POSTGRES_APP_USER=sycumain_app
POSTGRES_APP_PASSWORD=<different openssl rand -hex 32>
SECRET_KEY=<different openssl rand -hex 32>
MALWARE_SCANNER=clamav
CLAMAV_IMAGE=<reachable image ref>
CLAMAV_PLATFORM=linux/amd64
```

(Use different passwords/secrets and database names for staging and production.)

### Build-time vs runtime variables

| Variable | When | Where |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | **Build-time** for `web` (inlined into the browser bundle; in Compose `build.args` = `${APP_ORIGIN}`). Also set at runtime for consistency. Changing it requires a rebuild/redeploy, not just a restart. | Compose handles this from `APP_ORIGIN`; no manual build variable needed. |
| `API_INTERNAL_URL` | **Build-time** for `web` rewrites (default `http://api:8001` in the Dockerfile and Compose build args) and runtime for server-side calls. | Compose sets both; do not change unless the API service name changes. |
| All API settings (`DATABASE_URL`, `SECRET_KEY`, `CORS_ORIGINS`, `MALWARE_SCANNER`, `STORAGE_*`, `SEED_DEMO_DATA`, etc.) | **Runtime** only | `docker-compose.coolify*.yml` (`x-production-env`). No secret is baked into any image; `.dockerignore` excludes all `.env*` files. |
| `POSTGRES_*`, `COMPOSE_PROJECT_NAME` | **Runtime** / Compose interpolation | Coolify Environment Variables. |

### Persistent Storage bind mounts (exact)

The bind mounts are declared directly in each environment's Compose file with
literal host paths (`docker-compose.coolify.yml` for staging,
`docker-compose.coolify.prod.yml` for production), so Coolify's "Persistent
Storage" fields stay empty (storage is not added a second time through the UI).
Literal paths are used because Coolify rejects `${...}` variables in Docker
volume sources. Verify the host paths:

| Environment | Host path | Container path | Service | Owner / mode |
|---|---|---|---|---|
| Staging | `/srv/sycu/management/staging/postgres` | `/var/lib/postgresql/data` | `postgres` | `70:70`, `drwx------` |
| Staging | `/srv/sycu/management/staging/uploads` | `/app/var/storage` | `api` | `10001:10001`, `0750` |
| Production | `/srv/sycu/management/prod/postgres` | `/var/lib/postgresql/data` | `postgres` | `70:70`, `drwx------` |
| Production | `/srv/sycu/management/prod/uploads` | `/app/var/storage` | `api` | `10001:10001`, `0750` |
| Both | `/srv/sycu/archive` | not mounted | — | host-only archive location |
| Backups | `/srv/sycu/backups/management/staging` and `/srv/sycu/backups/management/prod` | host-only | — | written by `scripts/coolify-backup.sh` |

ClamAV signatures use the named Compose volumes `clamav_db` / `clamav_run`
(scoped per `COMPOSE_PROJECT_NAME`), not persistent user data. No anonymous
volumes are declared.

---

## 4. Database initialization, migrations and clean production policy

**Production starts empty.** Compose sets `SEED_DEMO_DATA=false` and
`ENVIRONMENT=production`. The API's startup lifespan reconciles only roles and
permissions (the access-control contract needed for authorization); it skips
the demo users, demo students, housing/immigration/academic demo catalogues
and sample data. The API production validator refuses to start if
`SEED_DEMO_DATA` is true, so a dev seed cannot run by accident.

**Migration order on deploy (one-shot services, same stack):**

1. `postgres` starts and becomes healthy (`pg_isready`).
2. `migrate` runs `python -m alembic upgrade head` with the **owning** role
   `POSTGRES_USER`, `ENVIRONMENT=production`, `MIGRATION_CONFIRM=$POSTGRES_DB`.
   - Alembic's guard (`apps/api/alembic/env.py`) refuses to run unless the
     database name is explicitly confirmed, so it cannot migrate the wrong DB.
   - Migrations are ordered (single head `c2d3e4f5a6b7`) and additive, contain
     no dev/demo rows, and are idempotent at the schema level (`alembic` skips
     already-applied revisions). Running it on an empty database creates the
     full schema; running it on an up-to-date database is a quick no-op.
   - If migration fails, the service exits non-zero; Compose does not start
     `api` (condition `service_completed_successfully`). No health check is
     blocked or failed spuriously because the API container is not started
     until this step succeeds.
3. `provision-roles` creates the restricted runtime role (`POSTGRES_APP_USER`,
   non-superuser, no TRUNCATE, `audit_logs` INSERT/SELECT only) and verifies
   the grants. Idempotent; runs after the schema exists.
4. `api` starts uvicorn only (port `8001`). It waits for `migrate` and
   `provision-roles` to complete and for `postgres` to be healthy. Its
   healthcheck is `GET /ready` (DB + storage).
5. `web` starts Next.js after `api` is healthy.

Migrations **never** run inside the `api` container's start command, so a
restart of the API does not trigger schema changes and health checks are not
delayed by migration work. The API container also never runs a seed script.
`apps/api/tools/seed_load.py` and `tools/uat_seed.py` are separate tools and
are not called by the deployment; run them only deliberately, never in
production.

**Manual commands on the server** (from the Coolify deployment directory, or
copy the compose file into `/srv/sycu/management/<env>/compose/` with the env
file for reference):

```bash
# Show schema revision currently applied:
docker compose -p sycumain-prod \
  --env-file /srv/sycu/management/prod/compose/prod.env \
  -f /path/to/docker-compose.coolify.prod.yml run --rm migrate python -m alembic current

# Apply migrations explicitly (also runs automatically on the next deploy):
docker compose -p sycumain-prod \
  --env-file /srv/sycu/management/prod/compose/prod.env \
  -f /path/to/docker-compose.coolify.prod.yml run --rm migrate

# Create the first administrator (after the API has started at least once so
# roles exist). The temporary password is printed once and must be changed:
docker compose -p sycumain-prod \
  --env-file /srv/sycu/management/prod/compose/prod.env \
  -f /path/to/docker-compose.coolify.prod.yml run --rm --no-deps api \
  python -m app.cli bootstrap-admin --email registrar@example.edu
```

**First-deploy verification:**

```bash
curl -fsS https://management.example.edu/api/v1/health
curl -fsS https://management.example.edu/ready
curl -sS -o /dev/null -w '%{http_code}\n' https://management.example.edu/en/login
```

Bulk student imports then run through the normal authenticated API/UI
(`POST /api/v1/students/import/...`). They need no seed data; the first admin
account and any reference catalogues you choose to load are explicit operator
actions.

---

## 5. Backups

Backups go to `/srv/sycu/backups/management/{staging,prod}` (outside the data
directories). Run on the Coolify server:

```bash
# Production example (adjust env name for staging):
COMPOSE_PROJECT=sycumain-prod \
COMPOSE_FILE=docker-compose.coolify.prod.yml \
COMPOSE_ENV_FILE=/srv/sycu/management/prod/compose/prod.env \
UPLOADS_PATH=/srv/sycu/management/prod/uploads \
BACKUP_DIR=/srv/sycu/backups/management/prod \
./scripts/coolify-backup.sh
```

The script dumps PostgreSQL in custom format (`pg_dump -Fc`), archives the
uploads bind mount, verifies both artifacts are readable, and writes a
SHA-256 manifest plus `latest.txt`. Schedule it with cron or a systemd timer;
off-host retention is an operator policy. The previous named-volume backup
script (`scripts/backup.sh`) still applies to `docker-compose.prod.yml` and is
not used by the Coolify bind-mount stack.

---

## 6. Security and operations notes

- Only `web:3000` is routed by Coolify's proxy. `api:8001`, `postgres:5432`
  and `clamav:3310` have no published ports and are unreachable from the LAN
  or public network; verify with `docker compose ... ps` (no `0.0.0.0:` port
  mappings) and `ss -lntp` on the host.
- The browser talks to one HTTPS origin. Next.js rewrites `/api/*`, `/health`
  and `/ready` to `http://api:8001` over the private Compose network, so the
  session cookie stays same-origin (`Secure`, `SameSite=lax`) and
  `CORS_ORIGINS` contains exactly `APP_ORIGIN`.
- `CLAMAV_IMAGE` is the only image not on an ECR mirror. Document the actual
  mirror reference used on the server next to the Coolify environment
  variables; keep the digest pin so a scanner upgrade is deliberate.
- Coolify's proxy must be able to reach the container port; setting the domain
  to service `web` port `3000` in the UI is sufficient (Coolify joins the
  resource network automatically; no `coolify` external network is declared).
- No secrets are stored in the repository; templates use `REPLACE_ME`.
  `.dockerignore` excludes `.env` / `.env.*` from every build context.
