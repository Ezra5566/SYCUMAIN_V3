# V3 CI/CD Deployment Validation

**Date:** 2026-12-09
**Question this answers:** Is CI verified? Is CD verified, or only configured?

**Answer in one line:** **CI is verified and green. CD is configured, has never
run, and cannot deploy a published image as written.**

---

## 1. CI — verified

### 1.1 Workflow

`.github/workflows/ci.yml`. Triggers: push to `main`, every pull request,
manual dispatch. Permissions `contents: read`. Third-party actions are pinned to
exact commits. All databases are throwaway PostgreSQL service containers; a
`changes` job skips the expensive browser job for documentation-only diffs.

| Job | Proves |
|---|---|
| `changes` | decides whether a code gate is needed |
| `backend` | ruff; `alembic upgrade head` on an empty database; `alembic check`; `import app.main`; full pytest |
| `contract` | `apps/web/openapi.json` matches the live schema |
| `frontend` | frozen-lockfile install; types; lint; five-locale parity; production build; locale routes with Arabic RTL |
| `images` | both runtime images build; no environment files or keys inside; no test suite in the API image; production Compose resolves; template documents required variables; Node major matches the image and `engines` |
| `security` | no real `.env` tracked; pip audit (advisory); `pnpm audit --critical` (blocking) |
| `e2e` | the browser suite on a disposable stack (skipped for docs-only diffs) |

### 1.2 Executed runs

| Run | Commit | Result |
|---|---|---|
| `46325287928` | `8393713` | **all 7 jobs success**, browser suite included (2026-11-29) |
| `46361431074` | `9765fbf` (HEAD) | 6 of 6 executed jobs success; `Browser E2E` skipped — the diff was documentation only |

The two commits after `8393713` change only `README*.md` and `docs/*.md`
(confirmed with `git diff --name-only`), so the green browser run still describes
HEAD's code.

**CI conclusion: verified, blocking, and trustworthy for the code in the tree.**
Two earlier failures (`ee77b2b`, `92f944f`) are Dependabot branch runs, not
`main`.

### 1.3 What CI does not prove

1. The browser suite has not run against a **production image built from HEAD**
   with a seeded database. Production refuses demo seeding, so the specs cannot
   authenticate there without a fixture. The production-shaped rehearsal covers
   the server, not the UI journeys.
2. Nothing checks the **content** of `/app/var` in the API image. It does check
   for `.env`, `.git` and keys. That gap is exactly why B1 shipped.
3. The backend has no lockfile, so the API image is not byte-reproducible.
4. `pnpm audit --prod --audit-level critical` is the only blocking dependency
   gate; high and moderate findings are advisory.

---

## 2. CD — configured, never executed

### 2.1 What `release.yml` implements

Triggers: tag push `v*`, and manual dispatch with `version`, `environment`,
`rollback_to`, `run_migrations`, `backup_verified`.

| Job | Gate | Action |
|---|---|---|
| `build` | tag push or dispatch without `rollback_to` | validates semver; resolves `schema_expected_head` from `apps/api/tools/schema_revision.py`; logs in to GHCR with `GITHUB_TOKEN`; builds and pushes API and web images with two immutable tags each (version and commit-12); writes `release-manifest.json` with digests; uploads it for 90 days |
| `migrate` | dispatch + `run_migrations` + `DEPLOY_ENABLED` + environment approval | **fails** unless `backup_verified` is ticked; then runs `alembic upgrade head` on the host over SSH |
| `deploy` | dispatch + `DEPLOY_ENABLED` + environment approval + migrate success or skip | `docker login`, `compose pull`, `compose up -d`, then `GET $APP_ORIGIN/ready`; writes a run summary |
| `release` | tag push | creates a GitHub Release with the manifest attached |

Stated recovery policy: rollback moves images only; a rollback is valid only
when the target version's `schema_expected_head` equals the live
`alembic_version`; a forward revision is preferred after a migration; a live
restore is the last resort.

### 2.2 What has actually run

**Nothing.** Evidence:

| Item | Value |
|---|---|
| `gh run list --workflow release.yml` | empty |
| Tags in the repository | **none** |
| Environments `staging`, `production` | 0 |
| Repository variables (`DEPLOY_ENABLED`, `DEPLOY_PATH`, `APP_ORIGIN`) | 0 |
| Secrets (`DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`) | 0 |
| Branch protection on `main` | none |
| GHCR images for this repository | none known; no run has pushed, and listing needs a scope the current token lacks |

So every deployment job would be **skipped** by its `DEPLOY_ENABLED` condition.
No approval gate exists because no environment exists. No host has ever been
contacted.

### 2.3 CD defect that blocks the first real deployment (B3) — fixed 2026-12-10

> Fixed: `api`, `web` and `migrate` now run `${IMAGE_TAG}` images from GHCR, the
> composition has no `build:` stanza, and `pull` followed by `up` really pulls and
> runs the registry digests. Verified against a stand-in registry (pull, upgrade,
> digest-pinned rollback). `IMAGE_TAG` is required. Evidence:
> `docs/v3-release-blocker-remediation-and-rehearsal.md`. The text below records
> the defect as found.

`docker-compose.prod.yml` gave `api`, `web` and `migrate` a `build:` section and
**no `image:`**. `IMAGE_TAG` appeared nowhere in the file.

Observed on the rehearsal:

```
IMAGE_TAG=3.1.0 docker compose --env-file … -f docker-compose.prod.yml pull
  → Image clamav/clamav:stable Pulled
  → Image postgres:16-alpine Pulled
  (api, web, migrate: nothing)
```

`up -d` then builds `api` and `web` from whatever source sits in `DEPLOY_PATH`.
The consequence: the published, digest-recorded GHCR artifact is **not what
runs**, and the host must hold the full source tree. The `migrate` job has the
same problem — it would build a migration image on the host.

Until this is fixed, “deploy” means “rebuild from local source”, which is not a
controlled release.

### 2.4 Other CD weaknesses

| # | Weakness | Effect |
|---|---|---|
| 1 | `ssh-keyscan` without a pinned host key | trust on first use; a spoofed host could receive the deploy |
| 2 | No post-deploy rollback action; only a documented manual path | recovery depends on an operator reading a document |
| 3 | ~~No gate that the running digests equal the released digests~~ | partly fixed: the deploy job now prints the running API digest; comparing it with the manifest is still manual |
| 4 | Migration job and deploy job are separate SSH sessions | a failure between them leaves a migrated database with old images |
| 5 | `curl $APP_ORIGIN/ready` runs from the GitHub runner | fails or succeeds for network reasons that do not describe the host |
| 6 | Environment protection, required reviewers and branch protection are settings, not code | they can be absent without any workflow failing |
| 7 | ~~`CLAMAV_IMAGE` and `clamav:stable` float~~ | fixed: pinned by digest in the composition |

---

## 3. Deployment path validation performed on 2026-12-09

A disposable production-shaped stack was built and started on this machine to
test the mechanics that CD relies on. Project `sycumain-v3-rc-rehearsal`, its own
database and network, `Caddyfile.local`, host ports 8080/8443. Removed afterwards.

| Step CD performs | Result |
|---|---|
| Build both images from HEAD | pass |
| Resolve `schema_expected_head` | `f3b7c2d9e6a1` |
| `migrate` from an empty database | pass, 32 revisions |
| `provision-roles` | **fail** without `PGHOST`; pass with it (B2) |
| `compose pull` with a tag | pulls only infrastructure images (B3) |
| `up -d` | all healthy; correct order (postgres → clamav → api → web → caddy) |
| `/ready` through Caddy | 200, database and storage ok |
| Security headers and secure cookie | present |
| Five locales with Arabic RTL | pass |
| Bootstrap admin, login, `/me` | pass |
| Backup and restore verification | pass |
| Teardown | clean |

What this proves: the **server-side mechanics** of a deployment work. What it
does not prove: GHCR publication, GitHub approval gates, SSH from Actions.

### 3.1 Second rehearsal — release images, 2026-12-10

Project `sycumain-v3-rc2`, ports 8081/8443, a local `registry:2` standing in for
GHCR. Images were pushed, local tags deleted, then pulled and run by Compose:

| Step | Result |
|---|---|
| `pull` for `IMAGE_TAG=3.1.0-rc1` | API and web pulled; running image IDs equal the pushed digests |
| `migrate` from empty | 32 revisions → `f3b7c2d9e6a1` |
| `provision-roles` over TCP | 11 privilege checks pass |
| Fresh `documents` volume | 0 files (image hygiene fix holds) |
| `/ready`, headers, redirect, locales, RTL | pass |
| Scanner | clean PDF `CLEAN`; infected PDF `422 MALWARE_DETECTED`, nothing stored |
| Persistence | counts, revision and checksum unchanged across `down`/`up` |
| Backup and restore verify | pass with 2 real document rows, 0 checksum failures |
| Upgrade to `3.1.1-rc2`, rollback by digest | pass; schema and data unchanged |

What this still does not prove: a real GHCR publication, a real tag push, the
GitHub approval gate, SSH from an Actions runner, and a deploy on campus
hardware. `DEPLOY_ENABLED` remains off.

---

## 4. Required work before CD can be called operational

| # | Work | Owner | Blocking |
|---|---|---|---|
| 1 | Fix B3: give `api`, `web`, `migrate` an `image:` that uses `${IMAGE_TAG}`; pass the tag to `pull` and `up` | engineering | **done** |
| 2 | Fix B2: `PGHOST`/`PGPORT` on `provision-roles`, or `--host` in the script | engineering | **done** |
| 3 | Fix B1: exclude `apps/api/var` from the build context | engineering | **done** |
| 4 | Add a digest assertion after `up -d` | engineering | **partly done** (deploy prints the digest; no automatic comparison) |
| 5 | Pin the host key instead of `ssh-keyscan` | operations | no |
| 6 | Create `staging` and `production` environments with required reviewers | GitHub admin | yes |
| 7 | Add the three secrets **per environment**, and `DEPLOY_ENABLED=false` until rehearsal passes | GitHub admin | yes |
| 8 | Set branch protection with the six required checks | GitHub admin | no |
| 9 | Run one release in a scratch fork: tag, publish, pull, deploy to a disposable host | engineering | yes, for “verified” |
| 10 | Record a rollback rehearsal on that disposable host | engineering + operations | yes, for “verified” |

### Test plan for the first real CD run

1. Scratch fork or a staging copy of the repository.
2. Disposable host: one Linux VM, Docker, a temporary DNS name or
   `Caddyfile.local`.
3. Push tag `v3.0.0-rc1`; confirm GHCR pushes and `release-manifest.json`
   digests.
4. Dispatch with `environment=staging`, `run_migrations=true`,
   `backup_verified=true`; approve at the gate.
5. On the host: confirm the running image digests equal the manifest digests.
6. `GET /ready`; sign in as the bootstrap administrator.
7. Dispatch again with `rollback_to=v3.0.0-rc1`; confirm images roll and `/ready`
   stays green.
8. Destroy the host. Only then set `DEPLOY_ENABLED=true` for production.

---

## 5. Release trigger and tag validation

* Tag trigger is `v*`; the version is taken from the tag name minus `v`.
* The version must match `MAJOR.MINOR.PATCH`; otherwise the `build` job fails.
* `3.1.0` passes; `v3.1` and `release-3.1.0` fail.
* This logic has **never executed**. **[V]** no tags exist.

---

## 6. Image publication and immutability

* Registry: `ghcr.io/ezra5566/sycumain_v3-api` and `-web`.
* Two tags per image: the version and the 12-character commit.
* Digests and commit are written into `release-manifest.json`.
* Nothing in the workflow prevents re-pushing the same version tag. A retried
  `build` for the same version overwrites the tag. The **commit** tag makes the
  practical risk low, but “immutable” is a convention here, not an enforcement.
  Consider enabling GHCR tag immutability for version tags. **[U]**

---

## 7. Migration and backup ordering

The workflow enforces the right order in its conditions: a migration requires an
explicit request, an approval, and `backup_verified`; the deploy job accepts a
skipped migration so it can ship an image-only change. What it does **not** do:

* verify that the backup it was told about exists (it trusts the tick);
* take the backup itself;
* compare the live `alembic_version` with `schema_expected_head` before a
  rollback;
* stop the deploy when the migration left the schema ahead of the image.

The runbook covers these as operator steps.

---

## 8. Statement of status

| Question | Answer |
|---|---|
| Is CI verified? | **Yes.** Green on HEAD and fully green on `8393713`. |
| Is CD verified? | **No.** No run exists, no environment, no tag, no registry image. |
| Is CD configured? | Yes. It is still inert: no environment, no secrets, no tag run. |
| Can CD deploy the images it publishes? | **The configuration can**, and was proved against a stand-in registry on 2026-12-10 (pull, run, upgrade, digest-pinned rollback). GHCR itself is unpublished and unproven. |
| Is the deployment path safe to rehearse on campus? | B1–B4 are fixed and proved on disposable infrastructure. A campus rehearsal needs a host and `DEPLOY_ENABLED` left off, with manual commands from the runbook. |
| Is deployment to the university server enabled? | **No**, and it must stay off until the test plan in §4 passes. |
