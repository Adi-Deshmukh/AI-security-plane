---
phase: 01-application-foundation
plan: 07
subsystem: settings-api
tags: [settings, http-api, canary, secrets, csrf, problem-details, tdd]
requires:
  - phase: 01-05
    provides: protected_router, require_session/require_csrf, get_scope, API fixtures, route enumeration test
  - phase: 01-06
    provides: settings schemas and services (CredentialService, AIProviderService, ScanningPreferencesService, SettingsOverviewService)
provides:
  - aiscp.settings.router (protected /api/v1/settings routes)
  - AppError `extra` problem members
  - 409 problem for unique-violation races
  - tests/api/test_canary_secret.py (D-26 canary over API, errors, logs, DB)
affects: [01-08, 01-09, 01-10, phase-2 GitHub/AI clients]
tech-stack:
  added: []
  patterns:
    - "Route commits explicitly only when it must persist work before raising (ai-provider key failure)"
    - "Canary search over raw/base64/hex forms across responses, headers, logs and information_schema-driven DB columns"
    - "Patch sys.stderr inside the test body (pytest resets capture streams between setup and call)"
key-files:
  created:
    - platform/backend/src/aiscp/settings/router.py
    - platform/backend/tests/api/test_settings_api.py
    - platform/backend/tests/api/test_canary_secret.py
  modified:
    - platform/backend/src/aiscp/main.py
    - platform/backend/src/aiscp/core/errors.py
    - platform/backend/tests/api/test_route_security.py
    - platform/backend/tests/unit/test_errors.py
    - .planning/QUICKREF.md
key-decisions:
  - "Concurrent first-time saves: psycopg UniqueViolation IntegrityError maps to a generic 409 problem (no statement text); other IntegrityErrors stay 500"
  - "422 problems for extra_forbidden report loc at the parent (client-supplied key dropped) so a secret pasted as a key is never echoed"
  - "AppError(extra=...) carries non-secret problem members (config_saved) and refuses to override standard members"
requirements-completed: [SET-01, SET-02, SET-03, SET-04, SET-05, SET-06, SET-07, AUTH-05, AUTH-06, PLAT-06]
duration: ~25min
completed: 2026-12-08
---

# Phase 1 Plan 07: Settings HTTP API and Canary-Secret Test Summary

**Write-only `/api/v1/settings` API (overview, credentials, AI provider, scanning) on the protected router, with a canary test proving stored secrets never appear in any response, header, 422 body, log line or plaintext/bytea DB column**

## Performance
- Duration: about 25 minutes
- Tasks: 2/2 (TDD: RED, GREEN, canary + fix)
- Files: 3 created, 5 modified

## Accomplishments
- `platform/backend/src/aiscp/settings/router.py`: 7 protected endpoints: `GET /settings`, `GET|PUT|DELETE /settings/credentials/{kind}`, `PUT /settings/ai-provider`, `GET|PUT /settings/scanning`. The routes only parse, scope, call a service and return a schema. `{kind}` is typed `CredentialKind`, so an unknown kind gets a 422 problem.
- The AI provider route calls only `AIProviderService.update`. When `key_status == "failed"` it runs `db.commit()` and then raises a 400 problem with "AI settings saved, but the API key couldn't be saved." and `config_saved: true`. A test shows the config row survives the rollback in `get_db` and that no `ai_api_key` row exists afterwards.
- Mounted in `main.py`. `MIN_PROTECTED_ENDPOINTS` went from 3 to 10. The route-enumeration test passes unchanged: every settings route returns 401 without a session.
- `test_settings_api.py` has 30 tests: overview defaults, metadata-only key set, set/replace/remove audit, 404 on a second delete, blank or whitespace PUT leaves the value unchanged with no audit row, extra field gives 422 with no echo, undecryptable `k9` gives 200 with `status: "undecryptable"`, openai_compatible base_url rules, a single `credential.set` for an AI key write, scanning with 51 globs gives 422, every write without CSRF gives 403 with no audit change, every route without a session gives 401, and the 409 mapping.
- `test_canary_secret.py` uses random `ghp_` and `sk-ant-api03-` canaries, sets and then replaces them. It searches the raw, base64, urlsafe-base64 and hex forms in:
  - every GET route found from `app.routes`, plus every write and delete response (body and headers)
  - 8 invalid requests that carry the canary: extra field, canary as a key, malformed JSON, oversize value, unknown kind, bad provider, missing base_url, userinfo in base_url
  - logs captured at DEBUG, with `sqlalchemy.engine` at INFO
  - every text/varchar/json/jsonb column in `public`, found through information_schema
  - every bytea column, searched for the canary bytes
  - audit metadata

## Task Commits
1. Task 1 RED: `48a39fb` test(01-07): add failing settings API tests
2. Task 1 GREEN: `b121ace` feat(01-07): add settings HTTP API
3. Task 2: `aa0bece` test(01-07): add canary-secret test across API, errors, logs and DB (includes the 422 loc leak fix)

## Verification (actual output)
- `uv run pytest tests/api/test_settings_api.py tests/api/test_route_security.py -q` gave 37 passed
- `uv run pytest tests/api/test_canary_secret.py -q` gave 1 passed
- `bash platform/scripts/backend-gates.sh` exited 0: ruff "All checks passed!", "73 files already formatted", mypy "Success: no issues found in 71 source files", alembic "No new upgrade operations detected.", pytest **458 passed** (421 before)

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `AppError` had no `extra` members**
- **Found during:** Task 1 GREEN
- **Issue:** The plan requires a 400 problem with `extra.config_saved=true`, but `AppError` and its handler could not carry extra members.
- **Fix:** Added an `extra=` keyword. It refuses to override the standard keys (`type/title/status/detail/request_id`), and the handler now passes it to `problem_response`. Unit-tested.
- **Files:** `core/errors.py`, `tests/unit/test_errors.py`. **Commits:** b121ace, aa0bece

**2. [Rule 2 - Critical] Concurrent first-time saves raised an unhandled IntegrityError (500)**
- **Found during:** Task 1 (this hazard was flagged in the 01-06 handoff)
- **Fix:** A global handler maps an `IntegrityError` whose `orig` is a psycopg `UniqueViolation` to a generic 409 problem and logs only the constraint name. Other integrity errors still become a generic 500. Neither path renders the statement or its parameters. The router has no try/except, as the plan requires. The AI key sub-write is already caught inside `AIProviderService` (SAVEPOINT) and reported as `key_status="failed"`.
- **Files:** `core/errors.py`, `tests/api/test_settings_api.py`. **Commit:** b121ace

**3. [Rule 1 - Bug] 422 problems echoed a client-supplied key**
- **Found during:** Task 2 (the canary test failed: a body `{"<canary>": "x"}` returned `loc: ["body", "<canary>"]`)
- **Fix:** For `extra_forbidden`, the validation handler drops the last `loc` element, which is the unexpected key, and reports the error at the parent location. The test was not weakened.
- **Files:** `core/errors.py`, `tests/unit/test_errors.py`. **Commit:** aa0bece

## Known Stubs
None.

## Threat Flags
None. No new surface beyond the plan's threat register. T-01-36 to T-01-40 are mitigated and tested.

## Notes for Next Plans
- Frontend (01-08/09): on a 422, `extra_forbidden` errors now arrive with `loc: ["body"]`, so a client cannot read the offending key name from the response. A 409 `urn:aiscp:problem:conflict` means "retry".
- Any new route that might touch secrets should be added to the canary test. GET routes are discovered automatically.

## Self-Check: PASSED
- FOUND: platform/backend/src/aiscp/settings/router.py, tests/api/test_settings_api.py, tests/api/test_canary_secret.py
- FOUND commits: 48a39fb, b121ace, aa0bece
