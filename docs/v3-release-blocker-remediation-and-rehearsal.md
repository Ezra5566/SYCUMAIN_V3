# V3 Release Blocker Remediation and Isolated Deployment Rehearsal

Date: 2026-12-10 (Asia/Shanghai)
Repository: `Ezra5566/SYCUMAIN_V3`
Baseline commit: `9765fbf21da96b779736cf1ee68b479958a2fa42` (branch `main`)
Scope: B1–B4 from `docs/v3-final-release-readiness-audit.md`, plus N1, N4, N8, N9.

Every test here ran on a disposable local stack that has since been removed,
before any commit. Nothing here was tagged, pushed or deployed. V1 and the
development stack were not touched.

Legend: **[V]** = verified by a command whose output is quoted here. **[P]** =
previous evidence, not re-run. **[A]** = assumption or limitation.

---

## 1. Exact changed files

| File | Change | Blocks |
|---|---|---|
| `.dockerignore` | ignore `apps/api/var` (development uploads, seed PDFs, photos, test fixtures) | B1 |
| `docker-compose.prod.yml` | `image:` + `IMAGE_TAG` for `api`, `web`, `migrate`; no `build:` in production; `PGHOST`/`PGPORT` for `provision-roles`; `HTTPS_PORT:443` mapping; ClamAV pinned by digest; log rotation anchor; local-profile HTTPS redirect port | B2, B3, B4, N1, N8, N9 |
| `scripts/provision-db-roles.sh` | explicit `--host`/`--port`; runs `verify-audit-grants.sh` and fails if a privilege is wrong | B2, N4 |
| `scripts/verify-audit-grants.sh` | **new**: proves the application role is not a superuser, cannot create roles/databases, cannot UPDATE/DELETE/TRUNCATE audit history, cannot drop its triggers, and has no TRUNCATE on any table | N4 |
| `scripts/preflight-prod.sh` | **new**: refuses to start when the composition has a `build:` stanza, an image is missing, the subnet overlaps an existing Docker network, or a published port is busy | B4 |
| `infra/caddy/Caddyfile.local` | explicit HTTP→HTTPS redirect that keeps a non-default host HTTPS port | N1 |
| `.github/workflows/release.yml` | migration job logs in to GHCR, pulls `migrate`, then runs `migrate` **and** `provision-roles`; deploy prints the running image digest; web build fails when `APP_ORIGIN` is unset | B3 |
| `Makefile` | `prod-build` → `prod-pull`, plus `prod-images`, `prod-preflight`, `prod-provision` | B3 |
| `.env.production.example` | `IMAGE_TAG`, `IMAGE_REGISTRY`, `IMAGE_REPOSITORY`, digest overrides, `LOG_MAX_SIZE`, `LOG_MAX_FILES`, ClamAV pin note | B3, N8 |

No application source file changed. No migration was added, removed or edited.
`docker-compose.yml` and `infra/docker/Dockerfile.web` were already modified
before this work and are unchanged by it.

## 2. Image hygiene (B1)

Inspected before excluding: `apps/api/var` held 270 files (3.4 MB) — 246 PDFs,
23 PNGs, 1 JPEG, in `var/storage/{seed,general,student,student-photo}` and
`var/storage-test`. Nothing there is imported by the application: the storage
root is created at startup by `app/storage/local.py`. `docs/` stays in the image
because two reference catalogues are read at runtime.

| Check | Before | After |
|---|---|---|
| `find /app -name '*.pdf'` | 248 dev files under `/app/var` **[P]** | **0** **[V]** |
| `/app/var` in the API image | present, 248 files **[P]** | `No such file or directory` **[V]** |
| `COPY apps/api/ .` layer | — | 2.39 MB **[V]** |
| `docs/*.json` reference catalogues | present | present **[V]** |
| `app/`, `alembic/`, `tools/`, `scripts/` | present | present **[V]** |
| API image size | 848 MB **[P]** | 841,216,704 bytes (841 MB) **[V]** |
| Fresh `documents` volume | 349 entries, 0 DB rows **[P]** | `0` files **[V]** |

Layer sizes from `docker history`: `COPY docs/` 16.1 MB, `COPY apps/api/`
2.39 MB, `pip install` as before.

## 3. Compose and migration changes

**Images.** One variable selects the release for all three application services:

```yaml
x-api-image: &api-image "${API_IMAGE:-${IMAGE_REGISTRY:-ghcr.io}/${IMAGE_REPOSITORY:-ezra5566/sycumain_v3}-api:${IMAGE_TAG:?IMAGE_TAG is required, for example 3.1.0}}"
x-web-image: &web-image "${WEB_IMAGE:-${IMAGE_REGISTRY:-ghcr.io}/${IMAGE_REPOSITORY:-ezra5566/sycumain_v3}-web:${IMAGE_TAG:?IMAGE_TAG is required, for example 3.1.0}}"
```

`migrate` uses `*api-image`, so the schema is advanced by the same build the API
will run. `API_IMAGE`/`WEB_IMAGE` accept a full reference, including
`@sha256:`, which is the rollback-by-digest path. With `IMAGE_TAG` unset the
composition refuses to resolve:

```
error while interpolating services.api.image: required variable IMAGE_TAG is missing a value: IMAGE_TAG is required, for example 3.1.0
```
**[V]**

There is no `build:` stanza left in `docker-compose.prod.yml`; the preflight
check fails if one returns. PostgreSQL, ClamAV and Caddy keep their own images.

**No migrations changed.** Rehearsal advanced an empty database through 32
revisions to `f3b7c2d9e6a1`, the same head as the repository tree and the
development database. **[V]**

**Ports.** Caddy listens on 80/443 inside the container, so the mapping is now
`${HTTP_PORT:-80}:80` and `${HTTPS_PORT:-443}:443`. `Caddyfile.local` declares an
explicit HTTP block that redirects to `https://host:${HTTPS_PORT}` so a
non-default host port stays correct.

**Logs.** Every service uses `json-file` with `max-size=10m`, `max-file=5`
(`LOG_MAX_SIZE`, `LOG_MAX_FILES`). Verified on the API and PostgreSQL
containers: `{"Type":"json-file","Config":{"max-file":"5","max-size":"10m"}}`. **[V]**

**ClamAV.** Pinned by digest, not the `stable` tag:
`clamav/clamav@sha256:cc5dfc094ba3afcec914ce00a860e9263d24ac6625131fc69c943cdd2bae5f56`
(the `stable` image as published 2026-11-30). Upgrade is deliberate, through
`CLAMAV_IMAGE`. The ignored `CLAMAV_NO_FRESHCLAM` variable is removed; freshclam
runs by default.

**Subnet.** Still configurable through `PROD_NETWORK_SUBNET`. `preflight-prod.sh`
now compares it with every network on the host:

```
CONFLICT: existing network 'school-portal-prod_internal' uses 172.31.240.0/24
ERROR: PROD_NETWORK_SUBNET=172.31.240.0/24 overlaps an existing Docker network.
```
**[V]** With a free range (`172.31.252.0/24`) the same check passes and reports
the published ports. **[V]**

## 4. Release workflow changes

* The migration job now logs in to GHCR on the deployment host, runs
  `docker compose pull migrate`, then `run --rm migrate`, then
  `run --rm provision-roles`. Before, it ran `run --rm migrate` on a host with no
  local build and no host-side login, which cannot pull a private package.
* The deploy job prints the running API digest
  (`docker image inspect --format='{{index .RepoDigests 0}}'`) before `/ready`.
* The web build fails when repository variable `APP_ORIGIN` is unset instead of
  baking `https://portal.example.invalid`. Production no longer rebuilds the
  web bundle, so a wrong origin cannot be corrected on the host.
* Published names are unchanged and match the composition:
  `ghcr.io/ezra5566/sycumain_v3-api:<version>` and `…-web:<version>`, each also
  tagged with the 12-character commit.
* `DEPLOY_ENABLED` remains the gate. Nothing in this change enables CD.

## 5. Rehearsal

Disposable stack: project `sycumain-v3-rc2`, subnet `172.31.252.0/24`, host
ports 8081/8443, local `Caddyfile.local`, no volumes from any other stack.

**Registry.** GHCR cannot be exercised without publishing a package, which is not
authorized. A local `registry:2` on `127.0.0.1:5001` stood in for it: same
repository path, tags and digest semantics, different host. Images were pushed,
local tags deleted, and then pulled by Compose, so the pull path is real. **[V]**

| Image | Tag | Digest |
|---|---|---|
| `…/sycumain_v3-api` | `3.1.0-rc1` | `sha256:474f6a8a69d8e29d948ce9039598f9d2f1ecc057e356818a396cd5f4bd855e30` |
| `…/sycumain_v3-web` | `3.1.0-rc1` | `sha256:ce99ea64e18d588281347c5ad911c86b53540e3a4a3553927a8e6153b3a0d169` |
| `…/sycumain_v3-api` | `3.1.1-rc2` | `sha256:8db7b55327188fbb2f482cb5d06f765d36c3a4dcf61f70d3f1da79887894d43a` |
| `…/sycumain_v3-web` | `3.1.1-rc2` | `sha256:ce99ea64e18d588281347c5ad911c86b53540e3a4a3553927a8e6153b3a0d169` |

`3.1.1-rc2` differs from `3.1.0-rc1` only by the `org.opencontainers.image.version`
label and the web tag: it is a second *release identity*, not second code. The
upgrade and rollback below therefore prove the image-selection path, not a code
change. **[A]**

| # | Check | Result |
|---|---|---|
| 1 | Clean pull from the registry | `Image 127.0.0.1:5001/…-api:3.1.0-rc1 Pulled`, web pulled; all five images present **[V]** |
| 2 | Tags and digests | running API image ID `474f6a8a…`, exactly the pushed digest **[V]** |
| 3 | PostgreSQL and role provisioning | 11 privilege checks pass; `OK: 'sycumain_app' can read and append audit history, and cannot alter it.` **[V]** |
| 4 | Migrations from empty | 32 revisions → `f3b7c2d9e6a1` **[V]** |
| 5 | API and web startup | all services `healthy` in dependency order **[V]** |
| 6 | ClamAV health and scanning | `clamdcheck.sh` → `Clamd is up`; `daily.cld` built 2026-12-09 06:24, version 28206, 355,835 signatures; clean PDF → 201 `scan_status: CLEAN`; EICAR-in-stream PDF → 422 `MALWARE_DETECTED`, nothing stored **[V]** |
| 7 | Caddy HTTPS and headers | HSTS, `nosniff`, `DENY`, `strict-origin-when-cross-origin`, `Permissions-Policy`, `COOP`; `Server` absent **[V]** |
| 8 | Five locales and RTL | `en zh fr ar ru` login → 200; `/ar/login` contains `dir="rtl"` **[V]** |
| 9 | Bootstrap administrator and first login | admin created; login 200; `must_change_password`; password change 200; `/auth/me` 200; cookie `HttpOnly`, `Secure` **[V]** |
| 10 | Persistence across recreation | `down` then `up`: documents 2 → 2, users 1 → 1, revision unchanged, document checksum `794abaa4…` unchanged, volume files 2 → 2 **[V]** |
| 11 | Backup and restore | dump 252,996 bytes; document archive 6 entries; verify: 64 tables, 2 documents, 0 missing, 0 checksum failures **[V]** |
| 12 | Upgrade to a second release | `pull` + `up` moved API to `…:3.1.1-rc2` (`8db7b553…`), `/ready` ok, documents 2 **[V]** |
| 13 | Rollback to the previous image | digest-pinned `API_IMAGE`/`WEB_IMAGE` → running image `474f6a8a…`, `/ready` ok **[V]** |
| 14 | No database downgrade or data loss | revision stayed `f3b7c2d9e6a1`, documents 2, users 1 through upgrade and rollback **[V]** |

Additional observations:

* Only Caddy publishes ports (`8081→80`, `8443→443`). The API, PostgreSQL and
  ClamAV containers publish nothing; `docker inspect` shows `{"8001/tcp":null}`. **[V]**
* `http://localhost:8081/en/login` → `301` to `https://localhost:8443/en/login`. **[V]**
* API logs are JSON and carry `request_id` and `client_ip`, for example
  `{"message":"request_completed","request_id":"1d461034…","status_code":201,"client_ip":"172.31.252.1"}`. **[V]**
* The pinned ClamAV image is amd64-only; the host runs it emulated. Signatures
  updated normally. **[V]**

**Rollback safety.** `3.1.0-rc1` and `3.1.1-rc2` expect the same schema, so the
image rollback above is safe. In general an application-image rollback is only
safe when the database revision equals the `schema_expected_head` in the
target's `release-manifest.json`; after a forward migration the recovery path is
restore-from-backup or fix-forward, never `alembic downgrade`. That rule is
unchanged and is stated in the runbooks.

## 6. Teardown

`down -v --remove-orphans` removed all containers, the network and the six
volumes of `sycumain-v3-rc2`; the registry container was removed. No
`sycumain-v3-rc2` volume or network remains. **[V]**

The development stack (`school-portal-v2-web/api/db`) is still up and healthy;
V1 containers remain exited as before. No database volume, document volume,
backup or student record outside the disposable stack was touched. **[V]**

## 7. Remaining limitations

1. **GHCR is not exercised.** No package was published. The registry mechanics,
   tags and digests are proven against a stand-in; a real push and pull from
   `ghcr.io` is unverified. **[A]**
2. **CD has not run.** `release.yml` is syntactically valid and its image names
   match the composition, but no workflow run has executed the new steps.
   GitHub environments, secrets, variables and a disposable host are still
   required. **[A]**
3. **No commit, tag or PR.** The changes exist only in the working tree.
4. **The browser suite was not re-run.** No application source changed, so the
   122-test run against `8393713` still stands. It does not cover the new
   Compose behaviour. **[P]**
5. `/docs`, `/redoc` and `/openapi.json` still return 404 in production although
   the Caddyfiles route them (audit N3, not in the approved scope).
6. `release.yml` still uses `ssh-keyscan` (trust on first use) instead of a
   pinned host key (N10).
7. The API image is still not reproducible: there is no Python lockfile (N11).
8. Single uvicorn worker; capacity for campus load is unmeasured (N12).
9. The web `3.1.1-rc2` image is byte-identical to `3.1.0-rc1`; it proves the tag
   path, not a code upgrade.
10. A non-443 HTTPS port is correct for direct access and for the local
    profile's explicit redirect. With the public `Caddyfile` the automatic
    redirect still targets 443, so a public deployment should keep
    `HTTPS_PORT=443`.

## 8. Deployment-readiness verdict

**The production configuration is now deployable from published images.** The
remaining gaps are outside the approved scope or need external infrastructure:
a real GHCR publication, GitHub environment settings, a disposable university
host, and the real CD run.

* B1 **fixed and verified** on a built image.
* B2 **fixed and verified**, including the role's privileges.
* B3 **fixed and verified** against a registry: pull, run, upgrade, rollback.
* B4 **fixed and verified**: preflight refuses a conflicting subnet.
* N1, N4, N8, N9 **fixed and verified**; N3, N10, N11, N12 remain open.

Next step: review and authorize a commit and a scratch-fork tag push, then run
the first real CD dry run with `DEPLOY_ENABLED` still false.
