---
phase: 04-ai-remediation
plan: 04
subsystem: remediation
tags: [ai-remediation, api, tenant-isolation, csrf, audit, security]
requires:
  - 04-01 (Remediation model, RemediationLifecycle, codes.py, remediation_* settings, REMEDIATION_* audit actions)
  - 04-03 (checks JSON v1 shape produced by static_rescan)
provides:
  - aiscp.remediation.repository.RemediationRepository (get, lock_for_update, list_for_finding, count_for_finding, find_active, find_current, add)
  - aiscp.remediation.schemas (RemediationOut.from_model, RemediationListOut, PatchCheckOut, NewFindingOut, parse_checks, checks_allow_accept)
  - aiscp.remediation.service.RemediationService (request, list_for_finding, get, accept, dismiss)
  - "Routes: GET/POST /api/v1/findings/{finding_id}/remediations, GET /api/v1/remediations/{id}, POST /api/v1/remediations/{id}/accept, POST /api/v1/remediations/{id}/dismiss"
affects:
  - 04-05/04-06 worker (consumes queued rows created here; must respect the finding -> remediation lock order)
  - 04-07/04-08 frontend (consumes RemediationOut / RemediationListOut)
tech-stack:
  added: []
  patterns: [finding row lock serializes request/regenerate/accept/dismiss per finding, supersede+insert in one savepoint, server-side re-derivation of accept eligibility from stored JSON]
key-files:
  created:
    - platform/backend/src/aiscp/remediation/repository.py
    - platform/backend/src/aiscp/remediation/schemas.py
    - platform/backend/src/aiscp/remediation/service.py
    - platform/backend/src/aiscp/remediation/router.py
    - platform/backend/tests/api/test_remediations_api.py
  modified:
    - platform/backend/src/aiscp/main.py
    - platform/backend/tests/api/test_canary_secret.py
decisions:
  - "The AI-configured check is presence only (provider config row + ai_api_key credential row via repositories); the API never decrypts. An undecryptable key is queued and fails in the worker (ai_not_configured / key status), not at request time"
  - "Lock order is finding row, then remediation row, for request/regenerate and for accept/dismiss, so a regenerate and an accept on the same finding serialize instead of losing an update"
  - "Supersede of the current proposal and the insert of attempt n+1 run in one savepoint: a lost IntegrityError race undoes both and returns the raced active attempt (200)"
  - "Rejected/failed/queued/running attempts expose diff, explanation, edit range and checks as null/empty; only proposed/accepted/dismissed/superseded show the patch"
  - "Unknown or malformed checks JSON yields checks [] and accept_allowed false; accept is then refused (409)"
  - "AI-04 reject is exposed as dismiss; 'rejected' stays reserved for patch-guard rejection"
metrics:
  duration: ~30m
  completed: 2026-12-09
  tasks: 2
  files: 7
---

# Phase 4 Plan 04: Remediation Request and Review API Summary

Tenant-scoped, CSRF-protected operator API for AI remediation: request or regenerate a fix (queued attempt, dedupe on the active attempt, per-finding cap, supersede on regenerate, race-safe insert), read the current attempt plus history, and accept (current proposal only, no failed static check, re-derived server-side) or dismiss a proposal. Every mutation is audited. The finding lifecycle is never touched, and the API never calls an LLM, decrypts the AI key or touches git.

## What was built

- **repository.py**: every query filters by `organization_id`. `lock_for_update` and `find_current(for_update=True)` use `populate_existing` so a row cached in the identity map is re-read under the lock.
- **schemas.py**: lowercase `Literal` statuses and check values. `RemediationOut.from_model` rebuilds checks from stored JSON v1 and fixes `static_only=True` and `validation_notice="No sandbox or runtime validation was performed."`. It does not expose `model_notes`, lease fields, `requested_by`/`decided_by`, job `attempts`, provider error text or anything key-like.
- **service.py**:
  - `request`: locks the finding (org-scoped) and returns 404 for another tenant's id. Returns 409 for a fixed, removed or ignored finding, a repository with `can_read=false`, missing AI config or key, or the cap being reached. Returns an existing active attempt with 200 and no new audit event. Supersedes a current `proposed` attempt and inserts attempt n+1. Audit `remediation.requested` records `remediation_id`, `finding_id`, `attempt_number` and, when one was superseded, `superseded_remediation_id`.
  - `accept`/`dismiss`: lock the finding and then the attempt. Return 409 for non-proposed attempts, for accepting a non-current attempt, for accepting with a FAILED check or with unknown checks JSON, and for any re-decision. Audit `remediation.accepted`/`remediation.dismissed` records `diff_sha256`. Neither writes `Finding.status` or `FindingHistory`.
- **router.py**: `protected_router(tags=["remediations"])` with plain `def` routes (5). POST returns 201 when an attempt is created, otherwise 200. Registered in `main.py` after the findings router.

## Verification

- `uv run pytest tests/api/test_remediations_api.py tests/api/test_route_security.py`: 39 passed. These tests cover every behavior bullet in both tasks: request 201/200 dedupe, reopened allowed, supersede on regenerate, n+1 after rejected/failed/dismissed, cap 409, inactive finding 409, `can_read` 409, no AI and provider-without-key 409, cross-tenant 404 on all 5 routes, CSRF 403, no session 401, simulated IntegrityError race returning the raced attempt with no audit, list shape with hidden rejected patch, unknown checks version, accept leaving the finding `open` with an unchanged history count, failed-check accept 409 with dismiss 200, every non-proposed status 409, non-current proposed 409, and accept of a superseded attempt after regenerate 409.
- Acceptance greps: none of `aiscp.ai.client`, `resolve_ai_runtime`, `aiscp.gitsource` or `public_router` appears in service.py or router.py. `FindingHistory` and `finding.status =` do not appear in service.py. `remediations_router` is included in main.py.
- `bash platform/scripts/backend-gates.sh`: exit 0. ruff, format, mypy --strict (200 files), alembic upgrade/check, and **1477 passed**.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] The canary-secret sweep failed on the new GET route**
- **Found during:** Task 2 (full gates)
- **Issue:** `tests/api/test_canary_secret.py` fills the path parameters of every GET route and asserts none are left unfilled. `GET /remediations/{remediation_id}` was unknown to it.
- **Fix:** The sweep now POSTs a fix request for its seeded finding, asserts 201 and checks that this response is canary-clean, then passes `remediation_id` into the GET sweep. This extends secret-leak coverage to the new routes.
- **Files modified:** platform/backend/tests/api/test_canary_secret.py
- **Commit:** 9401582

**2. [Plan interface note] The AI-configured check does not use `CredentialService.metadata`**
- The plan's interface notes say `metadata()` does not decrypt, but it does: it trial-decrypts to report `ok`/`undecryptable`. To keep the API decryption-free, as D-"Execution model" requires, the service checks that the provider config row and the `ai_api_key` credential row exist through the settings repositories.

**3. [Test infra] Seed helpers commit**
- The API test session is savepoint-scoped, and a 4xx response rolls back to the last commit. The seed helpers therefore `commit()` so that reads made after a 409 still see the seeded rows.

## Known Stubs

None. Queued attempts do not progress until the worker plans (04-05/04-06) land. This is the planned execution model, not a stub.

## Threat Flags

None. The new surface is the 5 planned routes, all covered by T-04-17..T-04-22.

## TDD Gate Compliance

RED `cafdb29` -> GREEN `e0825ee` (Task 1). RED `6051689` -> GREEN `9401582` (Task 2).

## Self-Check: PASSED
