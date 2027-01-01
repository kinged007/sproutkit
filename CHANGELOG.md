# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.2] - 2027-01-01

Security release. A project on `v0.3.1` takes this tag with
`make upstream-pull TAG=v0.3.2` or the manual steps in `docs/UPGRADING.md`
section 2. It adds no migration. Read "Upgrade steps" before you upgrade. Each
adopter action is marked "Action".

### Upgrade steps

Perform them in this order.

1. Action, before upgrading, Postgres with NATS: export the audit events that
   the stream still holds (see "Check for past abuse" below). The stream drops
   them after 7 days, and the Helm chart's NATS keeps them only while its pod
   runs.
2. Action, before upgrading: set `SECRET_KEY` to a random value, for example
   from `openssl rand -hex 32`. Outside `ENVIRONMENT=development` and `test`
   the API does not start while `SECRET_KEY` is empty or has the default of the
   repository, the Helm chart or `.env.example`. An install that kept the Helm
   default sets `secretKey`, or the key in its `existingSecret`. Restart every
   API process. The change invalidates issued access tokens only: browsers and
   clients that hold a refresh token get new ones, and API keys, refresh
   sessions and stored secrets keep working.
   An install with `ENVIRONMENT` unset counts as development and is not
   stopped: set both `ENVIRONMENT` and `SECRET_KEY`.
3. Action, before upgrading, if you use the `FERNET_KEYS` value from
   `.env.example` to encrypt new secrets: append a random key, set
   `SECRET_ENCRYPT_VERSION` to its position and keep the old key, or stored
   secrets cannot be decrypted. The new release does not start otherwise. See
   `docs/OPERATIONS.md`, "Secrets".
4. Action, before upgrading, Docker Compose and Helm: the shipped files pass no
   mail settings to the API, so invitations stop working until you add them.
   Add `EMAIL_DRIVER=smtp`, `EMAIL_FROM` and `SMTP_*` under the `api` service
   `environment` (values in `infra/docker/.env` alone are not read), or to your
   Helm `existingSecret`. The chart's own secret has no mail settings, so Helm
   needs an `existingSecret`, which also holds `SECRET_KEY`, `FERNET_KEYS`,
   `DATABASE_URL`, `NATS_URL` and any other value you set through the chart's
   secret. `SSL_CERT_FILE` (step 6) needs the same, plus a mounted file; the
   chart has no value for a volume.
5. Action, while upgrading, Postgres only, and only if your audit column has
   type `uuid`. Check before you upgrade:

   ```
   SELECT data_type FROM information_schema.columns
   WHERE table_name = 'audit_log_entries' AND column_name = 'resource_id';
   ```

   `character varying`, which this repository's migrations create, needs
   nothing. `uuid` means your schema was built from the models, for example
   after `make db-squash`. Stop the old release, run
   `ALTER TABLE audit_log_entries ALTER COLUMN resource_id TYPE varchar(36);`
   then start the new one. Without it the new release saves no audit entries and
   audit search by id fails.
   Make the same change in your own baseline migration, or new databases get a
   `uuid` column again.
6. Action, after upgrading: check that mail is delivered, for example by
   requesting a password reset for your own account. With
   `AUTH_PASSWORD_ENABLED=false` a password reset sends nothing: instead send an
   invitation to an address that has no verified account. The API now verifies the mail server's certificate. With
   a self-signed or mismatched certificate every send fails while the request
   still succeeds. The failure appears only in the API log, and for invitation
   and notification email also in the audit log (`invitation.email_failed`,
   `notification.email_failed`); the daily digest only logs. For a private
   certificate authority set `SSL_CERT_FILE` in the process environment to a
   bundle that holds the public certificate authorities and yours: it also
   replaces the trust store for SSO and webhook calls. Otherwise correct
   `SMTP_HOST` or the certificate.
7. Action, after step 6 succeeds: revoke every pending invitation and send it
   again. Invitation tokens issued before the upgrade stay valid until the
   invitation expires.

### Changed

- Invitations. Responses carry `token` as null, except
  `GET /api/v1/invitations/mine` for an account with a verified email. Everyone
  else accepts from the invitation email, so invitations need working SMTP.
  Members who are not owner or admin, and API keys, can invite only into roles
  within their own permissions (#2105).
- SSO. A first sign-in links to or creates an account only when the provider
  asserts that the email is verified, and never links by email to a password
  account whose email is unverified (#2031). Identities that are already linked
  keep working. Action: check each provider. GitHub needs `emails_url`.
  Microsoft Entra needs the optional claims `email` and `xms_edov`, as
  described in `apps/api/.env.example` (#2121). A provider that sends no
  verified signal can no longer link or create accounts. The holder of an
  unverified password account verifies the email first, with the link from
  `POST /api/v1/auth/resend-verification` while signed in (the web app has no
  button for it). Do not set
  `OAUTH_AUTO_LINK_VERIFIED_EMAIL_ONLY=false` to work around a refusal: it lets
  an unverified address take over an account.
- API keys. A key can no longer grant permissions it does not hold, rename
  roles or set a member's password. It needs `profile:update` to change its
  creator's profile and notification preferences or to list their sessions
  (#2108), and workspace search returns only what its permissions allow
  (#2107). Action: add the missing permissions to keys that manage roles or
  members, and move role renames and password changes to a signed-in session.
- Setting another member's password requires every permission of that member's
  role. It is refused for an account that belongs to, or has a pending
  invitation to, another workspace: that user uses the password reset email, or
  a deployment admin sets the password. The permission rule does not limit
  owners, and neither rule applies to deployment admins.
- Roles. Only the workspace owner can name a role `admin` or rename the `admin`
  role. Action: review any custom role already named `admin`.
- Single-workspace mode. If the configured default role, `viewer` and `editor`
  are all missing, a newcomer gets the remaining role with the fewest
  permissions that holds nothing beyond the default viewer and editor
  permissions and is not named `admin`, and joins no workspace if there is none. Only an owner or admin
  can rename the auto-join roles. Action: keep `SINGLE_WORKSPACE_DEFAULT_ROLE`
  set to an existing role.
- `GET`, `PATCH` and `DELETE /api/v1/workspaces/{id}` answer 403 when
  `X-Workspace-ID` names another workspace. Action: API clients send the same
  workspace in both places.

### Security

- The workspace routes check permissions more strictly.
- Invitation tokens reach only the invited address.
- Invitations, role changes, reactivation, API key creation and password
  setting are limited to what the caller and its API key hold.
- The member routes no longer let a caller set their own password or revoke
  their own sessions.
- The API refuses published signing secrets in production (#2125).
- SSO requires a verified email before it links an account (#2031).
- The SMTP server's certificate is verified (#2102).
- Audit entries are saved on Postgres (#1589). The table now grows there; it is
  kept indefinitely unless you set `AUDIT_LOG_RETENTION_DAYS`. A schema with a
  `uuid` column needs upgrade step 5.
- An API key needs `profile:update` to act on its creator's profile (#2108).
- People who left, were removed or are suspended receive no new conversation
  messages or titles (#2106).
- Workspace search with an API key respects the key's permissions (#2107).

### Check for past abuse

The audit log cannot answer this on Postgres. Versions up to and including
`v0.3.1` saved no audit entries there, so an empty audit log proves nothing, and
entries exist only from this upgrade on. On SQLite, earlier entries exist (all
but "acknowledge all notifications"): read them at `GET /api/v1/audit` per
workspace and `GET /api/v1/admin/audit` for deployment admins.

Before you start, take a database backup, keep your logs, and set
`API_KEY_RETENTION_DAYS=0` so that revoked and expired keys are not deleted
while you look (with Docker Compose, under the `api` service `environment`).

#### Events that survive outside the audit table (Postgres)

- **NATS event stream** (`EVENT_BUS_DRIVER=nats`, the Docker Compose and Helm
  default). It keeps every audit event for 7 days, with actor, action, details
  and IP address. Export it as soon as you can. Save this as `export.py`:

  ```python
  import asyncio, json, os
  import nats

  async def main():
      nc = await nats.connect(os.environ["NATS_URL"])
      sub = await nc.jetstream().subscribe("audit.entry.created", ordered_consumer=True)
      while True:
          try:
              msg = await sub.next_msg(timeout=5)
          except nats.errors.TimeoutError:
              break
          when = msg.metadata.timestamp.isoformat()
          print(json.dumps({"published": when, **json.loads(msg.data)["payload"]}))
          if msg.metadata.num_pending == 0:
              break
      await nc.close()

  asyncio.run(main())
  ```

  Run it in the API container, for example
  `docker compose -f infra/docker/docker-compose.prod.yml exec -T api python - < export.py > audit-events.jsonl`
  or `kubectl exec -i deploy/<api deployment> -c api -- python - < export.py > audit-events.jsonl`.
  The output holds personal data.
- **API log**. Each failed write logged
  `subscriber audit.entry.created/on_audit_entry failed` (in-process bus) or
  `handler failed for audit.entry.created` (NATS), followed by a traceback. Its
  `[parameters: ...]` line gives the workspace id (absent for account events),
  resource type, resource id and action, with the log line's time. It gives no
  actor and no IP address. For events whose resource id is not a
  UUID the parameters are empty.

#### Current data (Postgres and SQLite)

Run these against the database. Replace `2026-01-01` with the date from which
you want to look.

```sql
-- Deployment admins.
SELECT email, created_at, last_login_at FROM users WHERE is_superuser;

-- Current workspace owners and admins.
SELECT w.name AS workspace, u.email, r.name AS role, m.status, m.created_at, m.updated_at
FROM workspace_members m
JOIN workspaces w ON w.id = m.workspace_id
JOIN users u ON u.id = m.user_id
JOIN roles r ON r.id = m.role_id
WHERE lower(r.name) IN ('owner', 'admin')
ORDER BY w.name, r.name, u.email;

-- Roles with wide permissions, most recently changed first.
SELECT w.name AS workspace, r.name AS role, r.system, r.permissions, r.created_at, r.updated_at,
       (SELECT count(*) FROM workspace_members m WHERE m.role_id = r.id) AS members
FROM roles r
JOIN workspaces w ON w.id = r.workspace_id
WHERE CAST(r.permissions AS TEXT) LIKE '%"*"%'
   OR CAST(r.permissions AS TEXT) LIKE '%member:create%'
   OR CAST(r.permissions AS TEXT) LIKE '%member:update%'
   OR CAST(r.permissions AS TEXT) LIKE '%member:delete%'
   OR CAST(r.permissions AS TEXT) LIKE '%role:create%'
   OR CAST(r.permissions AS TEXT) LIKE '%apikey:create%'
   OR CAST(r.permissions AS TEXT) LIKE '%profile:update%'
   OR CAST(r.permissions AS TEXT) LIKE '%webhook:create%'
   OR CAST(r.permissions AS TEXT) LIKE '%webhook:update%'
ORDER BY r.updated_at DESC;

-- Recent memberships.
SELECT w.name AS workspace, u.email, r.name AS role, m.status, m.created_at, m.updated_at
FROM workspace_members m
JOIN workspaces w ON w.id = m.workspace_id
JOIN users u ON u.id = m.user_id
JOIN roles r ON r.id = m.role_id
WHERE m.created_at >= '2026-01-01' OR m.updated_at >= '2026-01-01'
ORDER BY m.updated_at DESC;

-- Invitations, with who sent them.
SELECT w.name AS workspace, i.email, r.name AS role, i.status, s.email AS invited_by,
       i.created_at, i.accepted_at
FROM invitations i
JOIN workspaces w ON w.id = i.workspace_id
LEFT JOIN roles r ON r.id = i.role_id
LEFT JOIN users s ON s.id = i.invited_by_user_id
WHERE i.created_at >= '2026-01-01' OR i.accepted_at >= '2026-01-01'
ORDER BY i.created_at DESC;

-- API keys, with creator and permissions.
SELECT w.name AS workspace, k.name, k.key_prefix, u.email AS created_by, k.permissions,
       k.created_at, k.last_used_at, k.expires_at, k.revoked_at
FROM api_keys k
JOIN workspaces w ON w.id = k.workspace_id
LEFT JOIN users u ON u.id = k.created_by_user_id
ORDER BY k.created_at DESC;

-- Webhook subscriptions.
SELECT w.name AS workspace, s.url, s.events, s.active, u.email AS created_by,
       s.created_at, s.updated_at
FROM webhook_subscriptions s
JOIN workspaces w ON w.id = s.workspace_id
LEFT JOIN users u ON u.id = s.created_by_user_id
ORDER BY s.updated_at DESC;

-- Deliveries whose subscription has been removed.
SELECT d.workspace_id, d.subscription_id, count(*) AS deliveries,
       min(d.created_at) AS first_seen, max(d.created_at) AS last_seen
FROM webhook_deliveries d
WHERE NOT EXISTS (SELECT 1 FROM webhook_subscriptions s WHERE s.id = d.subscription_id)
GROUP BY d.workspace_id, d.subscription_id;

-- Linked SSO accounts.
SELECT u.email, o.provider, o.subject, o.created_at, u.password_hash IS NOT NULL AS has_password,
       u.email_verified_at
FROM oauth_accounts o
JOIN users u ON u.id = o.user_id
ORDER BY o.created_at DESC;

-- Sign-ins and sessions. `revoke_reason` 'password': ended by a password change or reset.
SELECT u.email, t.created_at, t.ip_address, t.user_agent, t.revoke_reason, t.revoked_at
FROM refresh_tokens t
JOIN users u ON u.id = t.user_id
WHERE t.created_at >= '2026-01-01' OR t.revoked_at >= '2026-01-01'
ORDER BY t.created_at DESC;
```

What to do with the results:

- Confirm unknown owners, admins, members, roles and invitations with the
  workspace owner, and remove what nobody accounts for.
- Revoke API keys you do not recognise, and replace keys that had
  `profile:update`, `role:create`, `member:create` or `member:update`.
- Remove webhook subscriptions with unknown destinations. A webhook keeps
  receiving data until it is removed.
- For an SSO link on a password account whose email was never verified, ask the
  holder of that address whether they set the password and linked the provider.
  If not, have the address holder reset the password, delete the row in
  `oauth_accounts` (there is no API for it), and revoke that account's API keys.
- If the network path to the mail server is not trusted, change the SMTP
  password.
- If `SECRET_KEY` was a published value, anyone could act as any user. Review
  all of the above and the list of deployment admins.

#### Access and proxy logs, database logs

The API and reverse proxy access logs give method, path, status, time and
client address. Look for unfamiliar addresses, and for successful
`POST /api/v1/users/{id}/password`, `DELETE /api/v1/users/{id}/sessions`,
`PATCH` or `DELETE /api/v1/workspaces/{id}`, and changes under
`/api/v1/roles`, `/api/v1/api-keys` and `/api/v1/webhooks`. Database statement
logs, where you have enabled them, show the writes themselves.

#### What cannot be determined

- What was read. No version records reads, and the access log does not record
  the workspace headers.
- On Postgres, who made a past change, beyond the creator and inviter columns
  above, unless the NATS export or an access log covers it.
- Earlier values: former role permissions, former names, former passwords.
- Removed members, deleted webhook destinations, and revoked API keys that the
  cleanup job already deleted (by default 30 days after revocation), and API
  keys of deleted users. Compare with older backups.
- A deleted workspace and its contents, unless you have a backup.
- Anything older than your logs and backups.

## [0.3.1] - 2026-12-11

Upgrade-hardening release. A project on `v0.3.0` takes this tag with
`make upstream-pull TAG=v0.3.1` or the manual steps in `docs/UPGRADING.md`
section 2. No adopter action is required for a project that follows the
template migration rule below. Each adopter action is marked "Action".

### Added

- `make upstream-pull TAG=vX.Y.Z` takes a template release into a root checkout
  (merge) or a prefix checkout (squashed subtree pull), records the tag in
  `.template-version`, runs the path report and then `make db-check`. It never
  pushes. `docs/UPGRADING.md` names it as the preferred path and keeps the
  manual steps. No adopter action; use it if you want (#1983).
- `make upgrade-check` and the CI job `upgrade-check` upgrade each tag listed in
  `scripts/upgrade-tags.txt` (`v0.2.0`, `v0.3.0`) to the current tree with
  `make api-migrate` and assert the result. The job runs only in the template
  repository. Maintainer tooling only; no adopter action (#1985).

### Changed

- `make db-check` fails when a template migration in `apps/api/alembic/versions/`
  depends on a project migration (`down_revision` or `depends_on` names a
  revision in `apps/api/alembic/project_versions/`). Before, this passed with two
  heads left. A project migration that depends on a template migration still
  passes. Action: if a template-side revision of your project depends on a
  project revision, `make db-check` now fails; move that revision to
  `apps/api/alembic/project_versions/` or remove the dependency (#1982).
- `make release-notes` fails when `TEMPLATE_PATHS` gains or loses a pattern in
  the range and `CHANGELOG.md` has no added line naming it, so a promotion
  cannot change the project-owned paths silently. `docs/UPGRADING.md` section 7
  is one ordered list that starts with a before-you-pull step. Maintainer
  tooling and docs only; no adopter action (#1981, #1984).

## [0.3.0] - 2026-12-09

Third template release. A project seeded from `v0.2.0` takes this tag by
following `docs/UPGRADING.md` section 2 and then section 7, which includes the
section 6 steps. Each adopter action is marked "Action" below.

### Added

- Project-owned paths `apps/api/tests/project/**`, `apps/web/e2e/project/**`
  and `docs/project/**`: put your own API tests, web e2e specs and docs there
  and template updates do not touch them (#1973).
- Adopter events on NATS: a subject can have several handlers, each with its own
  durable consumer (#1975). Action: before the first start of the new API
  build, drain and delete the old NATS stream (`SAAS_TEMPLATE`, or a work-queue
  `SPROUTKIT`) as described in `docs/UPGRADING.md` section 6.
- The product name is configurable through `APP_NAME` (API) and `VITE_APP_NAME`
  (web). Defaults are `sproutkit-api` and `SproutKit` (#1958).
- `make release-candidate SHA=<sha>` for a local click-through of a promotion
  candidate; it does not push, merge or tag (#1941).
- `docs/UPGRADING.md` documents the conflict rule for the first template sync
  (#1953), importing and updating as a git subtree (#1924), and the one-time
  rename moves (#1938).
- `docs/FLEET.md` documents the host-enforced branch model (#1937).

### Changed

- The template is rebranded from `saas-template` to SproutKit (#1911, #1938).
  Action: follow `docs/UPGRADING.md` section 7, which includes the
  one-time moves of section 6. The app reads and writes only the new names, so
  local data looks missing until it is moved:
  - Embedded Postgres data `~/.local/share/saas-template/pgdata` moves to
    `~/.local/share/sproutkit/pgdata`; the config file
    `~/.config/saas-template/.env` moves to `~/.config/sproutkit/.env`.
  - The database and role `saas_template` are renamed to `sproutkit`.
  - Compose volumes `saas-template_saas_template_pg` and
    `saas-template_saas_template_nats` move to `sproutkit_sproutkit_pg` and
    `sproutkit_sproutkit_nats`.
  - The NATS stream `SAAS_TEMPLATE` becomes `SPROUTKIT` (drain first, see
    #1975 above).
  - The Helm chart `infra/helm/saas-template` becomes `infra/helm/sproutkit`;
    delete the old workloads before `helm upgrade`.
  - Packages are renamed `sproutkit-api` and `sproutkit-web`; run
    `make api-install` and `make web-install`. Update an `APP_NAME` override.
- The demo extension is removable in one step: the `demo_widgets` migration
  moves to the project Alembic branch, and a derived project fully owns
  `apps/api/src/project/` (#1931). `TEMPLATE_PATHS` and the docs match.
- Project migrations generate portably: `make db-new-project` labels only the
  root, and `StringUUID` and `now()` render as `sa.Uuid()` and
  `sa.func.now()` for unedited SQLite and Postgres upgrades (#1933). Template
  branch migrations render portably as well (#1936).
- `scripts/check-template-paths.sh` is prefix-aware, so an update is reported
  correctly when the template is imported as a git subtree (#1924).
- The API pins Python 3.12 in `apps/api/.python-version`, so `uv sync` picks
  3.12 on machines whose default Python is newer (#1954). Run `make api-install`
  again.
- The web image and CI build on Node 24, read from `.nvmrc` (#1955).
- The web app and API ask search engines not to index them by default: robots
  meta tag, `robots.txt`, and an `X-Robots-Tag` header on nginx and API
  responses (#1956).
- The template URL in `docs/UPGRADING.md` points to `kinged007/saas-template`,
  and the template-paths CI self-test runs in the template repo (#1971).
- Maintainer tooling only, no adopter action: `make help` points the
  `label-contract` target at `docs/FLEET.md` (#1925), source-guard retargets a
  PR only on a violation (#1932), the merge queue uses the newest check run per
  name (#1939), fleet docs count only non-backlog PRs toward WIP (#1943),
  D-09 localisation is recorded as plumbing (#1935).
- Test-only, no runtime change: guard-coverage accepts externally registered
  permissions (#1940) and narrows its blanket `except` to
  `ModuleNotFoundError` (#1947); the API test suite no longer reads the
  developer's `.env` files (#1960).

### Fixed

- Workspace settings tabs added with `workspaceSettings.register()` open their
  own page (#1972). Action: add `import "./workspaceSettings";` to
  `apps/web/src/project/index.ts` once; see `docs/UPGRADING.md` section 4.
- Databases migrated at `v0.2.0` upgrade with `make api-migrate` alone (#1974). #1931
  moved the `demo_widgets` migration off the template branch, so the revision
  `20261122221005` that a `v0.2.0` database records no longer existed. The
  template branch keeps it as a no-op revision
  (`apps/api/alembic/versions/20261122221005_demo_widgets_bridge.py`), and the
  `demo_widgets` table is created by the project branch root. A project
  migration chained on `20261120132303` keeps working with no edit.
- The project-owned file
  `apps/api/alembic/project_versions/20261120132303_project_branch_root.py` now
  creates `demo_widgets`, and `20261201125644_demo_widgets.py` is deleted. The
  path check (`scripts/check-template-paths.sh`) skips project-owned files, so
  review this file in the update diff. An adopter who left the root unchanged
  merges it cleanly.
- A database created from untagged `dev` after #1931 records `20261201125644`.
  No release carries that revision. Run
  `cd apps/api && uv run alembic stamp --purge heads` once, then
  `make api-migrate`. Plain `alembic stamp heads` fails on the unknown revision.
  Do this only if the database has the `demo_widgets` table.

## [0.2.0] - 2026-12-01

Second template release. It carries the seven update-path slices
(#1799, #1800, #1801, #1804, #1812, #1813, #1879), so a project seeded from
`v0.1.0` takes this tag by following `docs/UPGRADING.md` alone.

- Seed commits: `v0.1.0` seeds `779577e` (left exactly as published);
  `v0.2.0` seeds `d6bd2c8` (`dev` head at release time).
- Adopter branch: `dev` until the promotion pipeline lands; `v0.2.0` is an
  ancestor of `dev`.

### Added

- API project extension seams: routers, models, settings, workflows, jobs and
  permissions load from `apps/api/src/project/` via `EXTENSION_MODULES` with no
  template edits; removable `demo_*` example included (#1812).
- Web project extension seams: resources, routes, menu items, permission map
  and types in `apps/web/src/project/` (#1879).
- `TEMPLATE_PATHS` manifest, `scripts/check-template-paths.sh` rename report
  and advisory CI job: names which paths the template owns and which a derived
  project owns (#1813).
- Project Alembic branch root (`20261120132303_project_branch_root.py`) with
  `Makefile` / `db-check` support for the second migration branch (#1804).
- `docs/UPGRADING.md` seed/update procedure as merged to `dev` (#1801).

### Fixed

- `make db-new` emits 14-digit timestamp revision ids per D-04, so a template
  migration and a project migration never share an id (#1800).

### Removed

- 44 generated and agent-local files untracked and ignored, so a fresh clone no
  longer carries `_bmad-output/`, `review-artifacts/`, `.codesight/` or
  `plans/` (#1799).

## [0.1.0] - 2026-11-20

### Added

- `docs/UPGRADING.md`: the one supported seed path (pinned release tag/commit,
  read-only `template` remote) and the per-release update procedure
  (`template-sync/<tag>` branch, merge, review, verify). First release tag `v0.1.0`.
