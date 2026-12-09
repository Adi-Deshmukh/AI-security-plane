---
phase: 04-ai-remediation
plan: 01
subsystem: backend/remediation
tags: [remediation, state-machine, migration, alembic, config, audit]
requires:
  - findings table (0004)
  - audit_events append-only trigger and ck_audit_events_action (0001/0004)
provides:
  - aiscp.remediation.codes (RemediationState, RemediationReasonCode, CheckName, CheckResult, VALIDATION_NOTICE, CHECKS_SCHEMA_VERSION)
  - aiscp.remediation.models.Remediation (table remediations)
  - aiscp.remediation.lifecycle.RemediationLifecycle (worker vs operator transitions)
  - remediation_* settings in aiscp.core.config.Settings
  - AuditAction.REMEDIATION_{REQUESTED,PROPOSED,REJECTED,FAILED,ACCEPTED,DISMISSED}
  - migration 0007 (head)
affects:
  - 04-02 patch pipeline, 04-03 static re-scan, 04-04 API, 04-05 worker, 04-07 UI (all build on these names)
tech-stack:
  added: []
  patterns:
    - "Status/reason-code CHECKs mirrored byte-for-byte between ORM model and migration"
    - "Separate worker-only and operator-only lifecycle methods so AI output cannot select operator states"
    - "JSONB(none_as_null=True) on columns guarded by IS NOT NULL CHECKs"
key-files:
  created:
    - platform/backend/src/aiscp/remediation/__init__.py
    - platform/backend/src/aiscp/remediation/codes.py
    - platform/backend/src/aiscp/remediation/models.py
    - platform/backend/src/aiscp/remediation/lifecycle.py
    - platform/backend/migrations/versions/0007_remediations.py
    - platform/backend/tests/unit/remediation/__init__.py
    - platform/backend/tests/unit/remediation/test_lifecycle.py
    - platform/backend/tests/integration/test_remediation_schema.py
    - .planning/phases/04-ai-remediation/deferred-items.md
  modified:
    - platform/backend/src/aiscp/models.py
    - platform/backend/src/aiscp/audit/models.py
    - platform/backend/src/aiscp/core/config.py
    - platform/backend/tests/unit/test_config.py
    - platform/backend/tests/integration/test_migrations.py
decisions:
  - "All remediation statuses, reason codes, check names and results are lowercase snake_case in DB and API"
  - "RemediationLifecycle is session-free (in-memory transitions); callers own the session, commit and audit writes"
  - "Remediation.checks uses JSONB(none_as_null=True) so Python None is SQL NULL and cannot bypass patch_states_require_diff"
  - "Added ck_remediations_max_attempts_positive (mirrors scans) in addition to the planned CHECK list"
metrics:
  duration: ~15 min
  completed: 2026-12-09
  tasks: 2
  files: 14
---

# Phase 4 Plan 01: Remediation Contract Summary

This plan adds the persistent contract for AI remediation attempts. It defines lowercase status, reason-code and check enums, and a `remediations` table (ORM model plus migration 0007). The table's CHECK constraints tie each status to the columns that state requires. A deterministic lifecycle keeps worker transitions separate from operator transitions. The plan also adds fail-fast `remediation_*` settings and six `remediation.*` audit actions.

## What was built

- **`aiscp/remediation/codes.py`** (no SQLAlchemy import). It defines:
  - `RemediationState`, which has 8 states.
  - `ACTIVE_REMEDIATION_STATES` / `TERMINAL_REMEDIATION_STATES`.
  - `RemediationReasonCode`, split into 12 rejected codes and 6 failed codes, with the frozensets `REJECTED_REASON_CODES` / `FAILED_REASON_CODES`.
  - `CheckName`, `CheckResult`, `VALIDATION_NOTICE` and `CHECKS_SCHEMA_VERSION = 1`.
  - It does not reference `ScanFailureCode` or `PipelineFailure`.
- **`aiscp/remediation/models.py`**: the `Remediation(CreatedAtMixin, Base)` model.
  - It has every column the plan lists, including provenance, window and edit ranges, diff, checks, actors and the job lease copied from Scan.
  - Indexes:
    - partial unique index `uq_remediations_finding_id_active` (status queued/running)
    - `uq_remediations_finding_id_attempt_number`
    - queue index on status/created_at
    - lease index
    - tenant index `(organization_id, finding_id)`
  - CHECKs:
    - status and reason-code allow-lists
    - `rejected_or_failed_requires_code` (equality)
    - `patch_states_require_diff` (one-way implication)
    - `terminal_requires_finished_at`
    - `decided_requires_actor_time`
    - hex40 / hex64 format checks
    - diff and explanation length limits
    - attempt_number, attempts and max_attempts bounds
    - `edit_range_valid`
  - The model is registered in `aiscp/models.py` as `remediation_models`.
- **`aiscp/remediation/lifecycle.py`**: `ALLOWED_TRANSITIONS`, `InvalidRemediationTransition` and `RemediationLifecycle(clock=...)`.
  - Worker methods: `start`, `requeue`, `propose`, `reject(code)`, `fail(code)`.
  - Operator methods: `accept(actor_id)`, `dismiss(actor_id)`, `supersede()`.
  - `reject` accepts only rejection codes and `fail` accepts only failure codes; any other code raises `ValueError`.
  - Each method sets `started_at`, `finished_at` and `decided_at`/`decided_by`, and clears lease fields, as the CHECKs require.
- **Config:** 14 `remediation_*` settings with the planned bounds and defaults.
  - `remediation_denied_paths` is a NoDecode list split on commas.
  - The `_check_remediation_budgets` validator requires the AI request timeout to be less than the job timeout minus 30, and the lease to be shorter than the job timeout.
  - `.env.example` was not changed because it lists no scan settings.
- **Audit:** six `remediation.*` AuditAction values.
- **Migration 0007:** literal constants only (no `from aiscp`).
  - Creates the table and indexes.
  - Drops and recreates `ck_audit_events_action` with `PHASE4_AUDIT_ACTIONS`.
  - The downgrade restores the Phase 3 list as `NOT VALID`, then drops the indexes and the table.

## Verification

| Check | Result |
|-------|--------|
| `pytest tests/unit/remediation/test_lifecycle.py tests/unit/test_config.py` | 70 passed |
| `mypy src tests` (strict) | no issues, 183 files |
| `ruff check .` | all passed |
| `alembic upgrade head` + `alembic check` (under with_db_lock, test DB) | "No new upgrade operations detected." |
| `pytest tests/integration/test_remediation_schema.py test_migrations.py test_audit.py` | all passed (incl. duplicate-active-attempt IntegrityError, 0007 round trip with NOT VALID audit check) |
| Full `pytest` | 1309 passed |
| `bash platform/scripts/backend-gates.sh` | **exit 1**, caused by a pre-existing `ruff format --check` failure in `src/aiscp/scanner/rules/secrets.py`, a file this plan did not touch. Every other gate step was run individually and passed. See deferred-items.md. |

Acceptance greps: `superseded` and `redacted_range` are present in codes.py. There are no ScanFailureCode/PipelineFailure references. `remediation_models` appears on 2 lines of models.py. There are six `remediation.*` audit values. `remediation.accepted` is in 0007, and 0007 has no `from aiscp` imports.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] JSON `null` bypassed the `patch_states_require_diff` CHECK**
- **Found during:** Task 2 (schema test `test_patch_states_require_diff`)
- **Issue:** SQLAlchemy's JSONB type stores Python `None` as JSON `'null'`, not SQL NULL, so a `proposed` row with `checks=None` passed `checks IS NOT NULL`.
- **Fix:** `checks` is now `JSONB(none_as_null=True)`. This does not change the DDL, so `alembic check` is still clean.
- **Files modified:** platform/backend/src/aiscp/remediation/models.py
- **Commit:** f7d819f

**2. [Rule 2 - Missing check] Added `ck_remediations_max_attempts_positive`**
- This mirrors the Scan queue invariant (`max_attempts >= 1`). It is present in both the model and the migration.
- **Commit:** 4f8bccf / f7d819f

**3. [Naming] The plan's behaviour bullet says `operator_decide(r, accepted|dismissed)`; the action text specifies separate `accept`/`dismiss` methods.**
- The action text was followed (separate methods), and the tests exercise both.
- Lifecycle error messages follow the ScanLifecycle style: "Cannot transition remediation X from a to b."

## TDD Gate Compliance

- Task 1 followed the full cycle: RED in commit `232de2f` (the test commit; the tests failed with an import error and 4 config failures), then GREEN in commit `4f8bccf`.
- Task 2 (migration) has no separate RED commit. The migration and its tests were written in the same step and committed together in `f7d819f`. The schema tests still caught a real defect (deviation 1) before the commit.

## Deferred Issues

- The pre-existing `ruff format` violation in `scanner/rules/secrets.py` blocks `backend-gates.sh` at the format step. It is logged in `.planning/phases/04-ai-remediation/deferred-items.md`.

## Known Stubs

None. This plan is contract-only. No UI or API surface reads these rows yet; plans 04-04 onward will.

## Threat Model Coverage

- **T-04-01:** Worker methods cannot reach accepted/dismissed/superseded. `test_worker_can_never_reach_operator_states` and `test_operator_states_are_only_reachable_from_proposed` assert this.
- **T-04-02:** CHECKs tie status to reason_code, diff, finished_at and decided_at. The schema tests cover each of them, and the none_as_null fix closes the JSON-null bypass.
- **T-04-03:** The audit CHECK is widened. The downgrade uses NOT VALID and keeps the history row (round-trip test).
- **T-04-04:** `organization_id` is a NOT NULL FK, and the tenant index exists.
- **T-04-05:** Attempt, size and time limits are bounded settings with fail-fast cross-field validation.

## Commits

- 232de2f test(04-01): add failing tests for remediation lifecycle and settings
- 4f8bccf feat(04-01): remediation enums, model, lifecycle, settings and audit actions
- f7d819f feat(04-01): migration 0007 remediations table and widened audit CHECK

## Self-Check: PASSED

All created files exist and all three commits are present in `git log`.
