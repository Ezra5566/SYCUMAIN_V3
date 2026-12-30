# V3 Local Deployment Architecture

**Date:** 2026-12-09
**Purpose:** Describe the deployment the university will host on its own
infrastructure. Every number that depends on the campus is marked
**REQUIRES CONFIRMATION**. Nothing here was measured on university hardware.

Tags: **[V]** verified on this machine, **[P]** previous evidence,
**[A]** assumption, **[U]** unresolved.

---

## 1. Topology

```
                Campus users (browser, HTTPS)
                            │
                    DNS name → server IP
                            │
                  ┌─────────▼──────────┐
                  │  Caddy :443        │  TLS, HSTS, security headers
                  └───┬───────────┬────┘
        /api/* /health │           │ everything else
         /ready        │           │
                ┌──────▼─────┐ ┌───▼──────────┐
                │ api :8001  │ │ web :3000    │  Next.js standalone
                │ FastAPI    │ │              │
                └──┬──────┬──┘ └───┬──────────┘
                   │      │        │ (server-side calls to api:8001)
                   │      └────────┘
        ┌──────────▼────────┐   ┌──▼───────────────┐
        │ postgres :5432    │   │ clamav :3310     │
        │ volume pgdata     │   │ volumes clamav_* │
        └───────────────────┘   └──────────────────┘
                   │
        volume documents (/app/var/storage)
```

One public origin. The API is never published. The session cookie is
same-origin and `Secure`. Only Caddy binds host ports. **[V]** this exact shape
ran on this machine and answered `/health`, `/ready` and all five locale routes.

Properties that matter for the campus:

* **One origin** removes CORS and third-party-cookie problems.
* **The API is not reachable directly**, so the only way in is through Caddy.
* **Migrations are never automatic.** They are a separate command with a
  `MIGRATION_CONFIRM` guard. **[V]**
* **The application connects as an ordinary role**, not the database owner.
  Audit rows are append-only for that role. **[V]** (verified only after the
  B2 fix; see the audit §5.)

---

## 2. Server requirements — REQUIRES CONFIRMATION

The university must confirm or replace each row.

| Item | Proposed | Why | Status |
|---|---|---|---|
| Operating system | Ubuntu 24.04 LTS or RHEL 9 family | Docker Engine support, long support window | **REQUIRES CONFIRMATION** |
| Architecture | x86-64 | The published ClamAV image is **amd64 only**; arm64 runs it under emulation, which is slow | **[V]** upstream images |
| CPU | 4 vCPU | Next.js build and one API process | **[A]** |
| RAM | 8 GB | Rehearsal used ~1.24 GB idle, dominated by ClamAV (1.0 GB). A 4 GB host leaves no margin for builds | **[V]** measured, size **[A]** |
| Disk | 100 GB SSD, separate data volume | Images ~1.4 GB, ClamAV DB ~250 MB, database and documents grow | **[A]** |
| Docker | Docker Engine 27+ with the Compose v2 plugin | Uses `!override`, health-conditioned `depends_on`, build args | **[A]** |
| Host network | Outbound HTTPS for GHCR, ClamAV signatures and ACME; inbound 80/443 from campus users only | Image pulls, signature updates, certificate issue | **REQUIRES CONFIRMATION** |
| Server access | SSH with key authentication; no password login | `release.yml` deploys over SSH | **REQUIRES CONFIRMATION** |
| Time | NTP synchronised | Session expiry, audit timestamps, certificate validity | **REQUIRES CONFIRMATION** |

Do not size from these numbers without the campus load estimate.

---

## 3. Network and firewall

Inbound:

| Port | Source | Purpose |
|---|---|---|
| 443/TCP | Campus users (and staff VPN) | The portal |
| 80/TCP | Anywhere, only if ACME is used | Certificate issue and HTTP→HTTPS redirect |
| 22/TCP | Operations subnet | Administration and CD |

Outbound:

| Destination | Port | Purpose |
|---|---|---|
| GHCR (`ghcr.io`) | 443 | Image pull (if CD is enabled) |
| ClamAV mirrors (`database.clamav.net`) | 443 | Signature updates |
| ACME (`acme-v02.api.letsencrypt.org`) | 443 | Only with a public name |

Block database and API ports from the campus network. They are not published by
the production composition; keep it that way. **[V]**

If the campus is air-gapped, three things change: images must be loaded from
tarballs, the ClamAV database must be seeded by hand, and TLS must use an
institutional certificate or an internal CA. Plan that with IT before the
install.

---

## 4. DNS and name strategy

| Option | When to use | Consequence |
|---|---|---|
| Public name (for example `portal.scu.edu.cn`) with a public IP | Simplest | Caddy can use ACME |
| Campus-only name (`portal.scu.internal`) | Intranet only | No ACME; use an institutional certificate or Caddy's internal CA and install the root on user devices |
| IP address only | Not recommended | Certificates and secure cookies become a manual problem |

**REQUIRES CONFIRMATION:** the exact name, who owns the DNS zone, whether the
name resolves outside the campus, and whether a reverse proxy or WAF sits in
front. If a WAF exists, it must forward `X-Forwarded-Proto` and `X-Forwarded-For`
and must not drop the security headers.

`APP_ORIGIN` **must** equal the browser-visible origin, including the port. It is
baked into the web bundle at build time. A wrong value produces a portal that
renders but cannot call the API. **[V]** (the failure mode was observed when the
rehearsal origin did not match the published port).

---

## 5. TLS

| Path | Configuration | Status |
|---|---|---|
| Public name, ports 80/443 reachable | `infra/caddy/Caddyfile` (ACME), set `SITE_ADDRESS` and `ACME_EMAIL` | **[P]** not run publicly |
| Campus-only name | `infra/caddy/Caddyfile.local` (internal CA) plus root certificate distribution, **or** an institutional certificate mounted as PEM with `tls /cert.pem /key.pem` | **[V]** internal CA rehearsal |
| Institutional certificate | Add a `tls` line to the Caddyfile; keep the same routes and headers | **[A]** |

Known defect to fix first: `HTTPS_PORT` other than 443 does not map correctly
(audit N1). Serve on 443.

---

## 6. Persistent state

| Volume | Mount | Content | Backup |
|---|---|---|---|
| `pgdata` | `postgres:/var/lib/postgresql/data` | The database | Yes, `pg_dump` |
| `documents` | `api:/app/var/storage` | Uploaded documents and photos | Yes, tar archive |
| `clamav_db` | `clamav:/var/lib/clamav` | Signature database | No; re-downloads |
| `clamav_run` | `clamav:/run/clamav` | Socket | No |
| `caddy_data` | `caddy:/data` | Certificates and CA state | Recommended, small |
| `caddy_config` | `caddy:/config` | Autosaved Caddy config | No |

The database and the document store are **two independent pieces of state**.
A restore of one without the other leaves document rows whose bytes are missing,
or files whose rows are gone. Always back up and restore them as a pair, and
check the checksums. **[V]** `scripts/restore.sh` does exactly that.

Storage alternative: `STORAGE_BACKEND=s3` with the four `STORAGE_S3_*` values
moves documents to an object store. Use it if the university has one; then the
`documents` volume is not used and the backup becomes an S3 policy. **[A]**

---

## 7. Backup destination — outside the server

| Requirement | Proposed | Status |
|---|---|---|
| Destination | University file share or backup server, **not** the application host | **REQUIRES CONFIRMATION** |
| Transport | Mounted filesystem, or `scp`/`rsync` from a scheduled job | **[A]** |
| Frequency | Daily database and document backup; before every upgrade | **[A]** |
| Retention | 7 daily, 4 weekly, 3 monthly | **REQUIRES CONFIRMATION** |
| Integrity | SHA-256 manifest written by `backup.sh`; a monthly restore verification | **[V]** manifest exists |
| Encryption at rest | University policy; the dump contains personal data | **REQUIRES CONFIRMATION** |

`scripts/backup.sh` writes to `./backups` on the host by default. Point
`BACKUP_DIR` at the external destination. A backup on the same disk as the
database is not a backup.

---

## 8. Administrator access and recovery

* **First administrator:** `python -m app.cli bootstrap-admin --email …` creates
  one account with a one-time password and `must_change_password`. It needs the
  API to have started at least once. **[V]**
* **Routine recovery:** an administrator issues a time-limited temporary
  password (72 h by default) that must be replaced at first sign-in. **[P]**
* **Self-service reset:** off, because `PASSWORD_RESET_DELIVERY=disabled` and no
  mail relay exists. **[V]** Decide whether the university will supply SMTP.
* **Lost administrator:** there is no second administrative path. Keep the
  bootstrap command and one verified backup in the recovery procedure.
* **Host access:** two named operators with SSH keys and one break-glass account
  in a sealed store. **REQUIRES CONFIRMATION.**

---

## 9. Monitoring and maintenance

| Need | Now | Proposed |
|---|---|---|
| Process liveness | Docker health checks + `/health` | Keep |
| Service readiness | `/ready` (database + storage) | Poll every minute from the campus monitoring system |
| Errors | JSON logs with `request_id` | Ship to the campus log collector |
| Disk | none | Alert at 75 % and 90 % |
| Certificate expiry | Caddy renews | Alert if the certificate is under 21 days |
| ClamAV freshness | `daily.cld` timestamp | Alert if older than 48 h |
| Backups | none | Alert when no successful backup in 26 h |
| Updates | manual | Monthly patch window; re-read the runbook first |

Every service restarts automatically (`unless-stopped`), but an automatic
restart is not a repair. Alert on restarts.

---

## 10. Upgrade and rollback shape

> Updated 2026-12-10: the stack runs published images, not local builds. One
> release is selected by `IMAGE_TAG`; `API_IMAGE`/`WEB_IMAGE` accept a full
> `@sha256:` reference for digest-pinned rollback. The subnet is configurable and
> `scripts/preflight-prod.sh` refuses a start that would collide with an existing
> Docker network. Evidence: `docs/v3-release-blocker-remediation-and-rehearsal.md`.


* **Upgrade:** backup → verify → pull images → `migrate` → `provision-roles` →
  `up -d` → check `/ready`. Migrations are forward-only by policy.
* **Rollback of images:** valid only when the database revision equals the
  revision the older image expects. `release-manifest.json` records that value.
* **Rollback of data:** restore the database and the documents together, from a
  verified backup. This is a last resort with data loss up to the backup time.
* **Never** run `alembic downgrade` against institutional data; several
  revisions refuse it by design. **[P]**

---

## 11. Open architecture questions

1. Is the host reachable from the internet? This decides TLS, image pull and
   signature updates.
2. Is there an institutional reverse proxy or WAF? It changes the Caddy role.
3. Is there an SMTP relay? It decides whether self-service password reset can
   be enabled.
4. Is there an object store or a backup server? It decides where documents and
   backups live.
5. What is the expected concurrent user count and document volume? It decides
   the server size and the retention policy.
