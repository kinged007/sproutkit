# Plan: CONV-CFG-02 settings-vs-template check (#1827)

Spec: `specs/1827-settings-env-check/spec.md`.

## Approach

Add a CONV-CFG-02 block to `scripts/check-conventions.sh`, which runs as
`make conventions-check` and in the `conventions-check` CI job. The block takes
each 4-space-indented `name:` field in `apps/api/src/settings.py`, uppercases it
and requires a `^#? *NAME=` line in `apps/api/.env.example`. In the other
direction, every `NAME=` line in the template must be a field in a `settings.py`
under `apps/api/src/` (which includes the project settings) or
`EMBEDDED_DB_DIR`, which `db/embedded.py` reads from the environment.

## Files

- `scripts/check-conventions.sh`: the check.
- `apps/api/.env.example`: entries for `AUTH_IP_MAIL_MAX_ATTEMPTS`,
  `AUTH_IP_MAIL_WINDOW_SECONDS` (active, equal to the field defaults) and
  `EXTENSION_MODULES`. None is a secret. `EXTENSION_MODULES` is commented out:
  an explicit value makes a missing `src.project` a startup error
  (`src/extensions.py`), which would break removal of the demo area for anyone
  who copied the template to `.env`.
- `docs/architecture/CONVENTIONS.md`: remove the Known deviations row, update the
  rule's check and the CI check candidates row.
- `AGENTS.md`, `Makefile` help: list CFG-02 under `conventions-check`.

## Verification

- `make conventions-check` passes on the branch.
- A temporary field without a template entry prints `missing <NAME>` and fails.
- A temporary template entry without a setting prints `stale <NAME>` and fails.
- A commented-out entry counts as present.

## Rollback

Revert the PR. No runtime, schema or dependency change.
