# Tasks: CONV-CFG-02 settings-vs-template check (#1827)

## Phase 1 — Setup and reproduction

- [ ] T001 [AC-2] `scripts/check-settings-env.sh` — run the issue's one-liner on the untouched tree; confirm output is exactly three lines (`missing EXTENSION_MODULES`, `missing AUTH_IP_MAIL_MAX_ATTEMPTS`, `missing AUTH_IP_MAIL_WINDOW_SECONDS`)
- [ ] T002 [AC-1] `apps/api/.env.example` — confirm all three names absent (`grep -n -i "extension\|AUTH_IP_MAIL"` finds nothing) and note neighbour style at `AUTH_REGISTER_RATE_LIMIT_*` lines for the fix

## Phase 2 — Implementation

- [ ] T003 [P] [AC-1, AC-2, AC-3] `scripts/check-conventions.sh` — add the CONV-CFG-02 block (field extraction, `^#? *NAME=` lookup, `missing <NAME>` per gap, `stale <NAME>` per entry without a setting, non-zero exit)
- [ ] T004 [P] [AC-4] `apps/api/.env.example` — add the three missing entries with comments: `AUTH_IP_MAIL_*` active with the field defaults, `EXTENSION_MODULES` commented out
- [ ] T005 [P] [AC-5] `docs/architecture/CONVENTIONS.md` — remove the CONV-CFG-02 Known deviations row and update the `#1827` CI check candidates row
- [ ] T006 [AC-6] `Makefile`, `AGENTS.md` — list CFG-02 under `conventions-check`, which CI already runs

## Phase 3 — Polish (verification, smoke, quality gate)

- [ ] T007 [AC-1, AC-2, AC-3] verify: clean run passes; a synthetic field without a template entry fails with `missing <NAME>`; a stale entry fails with `stale <NAME>`; a commented-out entry counts as present (temporary probes, reverted after)
- [ ] T008 [AC-4, AC-5, AC-6] verify the three template entries, the absent deviations row, and `make conventions-check`
- [ ] T009 run the quality gate (`make api-lint`, `make api-test`, `make db-check`, trailing newline on edited files)
