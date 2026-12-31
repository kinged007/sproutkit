# Checklist: CONV-CFG-02 settings-vs-template check (#1827)

- [x] CHK001 Is AC-1 measurable? Yes — `make conventions-check` exits 0 on the finished branch (T007 verifies).
- [x] CHK002 Is AC-2 measurable? Yes — synthetic field produces `missing <NAME>` plus non-zero exit (T001 reproduces pre-fix with all three missing names, T007 verifies post-fix).
- [x] CHK003 Is AC-3 measurable? Yes — commented-out entry passes the `^#? *NAME=` lookup (T007 probes with a temporary `#` prefix).
- [x] CHK004 Is AC-4 measurable? Yes — both tunable names are present in the template under a comment with active values (T008); `EXTENSION_MODULES`, required by FR-001, is a commented-out entry.
- [x] CHK005 Is AC-5 measurable? Yes — no `CONV-CFG-02` row under Known deviations (T008 greps).
- [x] CHK006 Is AC-6 measurable? Yes — `make conventions-check` runs the check and CI runs that target (T008).
- [x] CHK007 Does every FR have a task? FR-001/FR-002 → T001, T003, T007; FR-003 → T003, T007; FR-004 → T004, T008; FR-005 → T005, T008; FR-006 → T006, T008; FR-007 → T003, T007.
- [x] CHK008 Does every AC appear in at least one task? AC-1 → T003 (build) + T007 (verify), T002 (repro); AC-2 → T001, T007; AC-3 → T007; AC-4 → T004 (build, three entries each with its own comment) + T008 (verify); AC-5 → T005, T008; AC-6 → T006 (build) + T008 (verify); AC-7 → T003 (build) + T007 (verify).
- [x] CHK009 Is any task unneeded by ACs or polish? No — T001/T002 are reproduction, T003–T006 are the fix, T007–T009 are verification plus the documented quality gate.
- [x] CHK010 Are all named files confirmed? Yes — `scripts/check-conventions.sh`, `apps/api/src/settings.py`, `apps/api/.env.example`, `docs/architecture/CONVENTIONS.md`.
- [x] CHK011 Are spec edge cases covered? Yes — digits/multi-underscore names (no mapping change, uppercase transform only), non-field indented lines (regex unchanged from the rule), spaces after the comment marker (`#? *` allows them), stale template entries (reported as failures, probed in T007) — the last two noted in the plan.
- [x] CHK012 Does the plan change only what the spec requires? Yes — no runtime, schema, migration, or dependency change.
- [x] CHK013 Is the placement decision recorded with rationale? Yes — the check is part of `scripts/check-conventions.sh`, one of the two placements the issue allows.
- [x] CHK014 Is the secret check resolved? Yes — none of the three is a secret.
- [x] CHK015 Does the plan address every pre-fix missing name? Yes — T001 expects all three (`EXTENSION_MODULES` plus the two tunables, verified by live repro), T004 adds all three, T007's clean-run probe can only pass with all three present; no allowlist, per the issue and spec Out of Scope.
