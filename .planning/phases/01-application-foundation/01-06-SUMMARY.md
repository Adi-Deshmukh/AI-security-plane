---
phase: 01-application-foundation
plan: 06
subsystem: settings
tags: [crypto, aes-gcm, settings, credentials, audit, tenant-isolation, tdd]
requires:
  - phase: 01-02
    provides: BadRequestError/NotFoundError, structlog setup
  - phase: 01-03
    provides: settings models, AuditService, Scope, db fixtures
provides:
  - aiscp.core.crypto (SecretBox, Sealed, build_aad, UndecryptableError)
  - aiscp.settings.schemas (request/response contract for plan 07)
  - aiscp.settings.repository (org-scoped repositories)
  - aiscp.settings.service (CredentialService, AIProviderService, ScanningPreferencesService, SettingsOverviewService, CredentialWriteError, AIProviderUpdateResult)
affects: [01-07, 01-10, phase-2 GitHub/AI clients]
tech-stack:
  added: []
  patterns:
    - "AES-256-GCM with AAD org|kind|row_id; row id generated before sealing"
    - "Decrypt failures map to status=undecryptable, never an exception out of metadata()"
    - "Secret fields wrapped in SecretStr in a before-model-validator so ValidationError input is masked"
    - "Optional sub-write in session.begin_nested() catching only named exception types"
key-files:
  created:
    - platform/backend/src/aiscp/core/crypto.py
    - platform/backend/src/aiscp/settings/schemas.py
    - platform/backend/src/aiscp/settings/repository.py
    - platform/backend/src/aiscp/settings/service.py
    - platform/backend/tests/unit/test_crypto.py
    - platform/backend/tests/unit/test_settings_schemas.py
    - platform/backend/tests/integration/test_settings_service.py
    - .planning/QUICKREF.md
  modified: []
key-decisions:
  - "Secret request fields are masked (SecretStr) before field validation so pydantic error 'input' never holds plaintext"
  - "Scanning categories are stored in canonical order (sast, secrets, dependencies); audit lists changed field names only"
  - "Empty-string base_url normalises to None; base_url limited to 2048 chars, no whitespace/control chars"
  - "CredentialService.remove also accepts request_id for audit correlation"
requirements-completed: [SET-01, SET-02, SET-03, SET-04, SET-06, SET-07, AUTH-08]
duration: ~35min
completed: 2026-12-08
---

# Phase 1 Plan 06: Secret Encryption and Settings Domain Summary

**AES-256-GCM SecretBox bound to org|kind|row AAD, plus write-only credential, AI provider, scanning preference and overview services on real Postgres with audit and tenant scoping**

## Performance
- Duration: about 35 minutes
- Completed: 2026-12-08
- Tasks: 2 (both TDD, RED then GREEN)
- Files: 7 source/test files created, plus `.planning/QUICKREF.md`

## Accomplishments
- `aiscp.core.crypto`: `SecretBox(key_ring)` seals with the active key and a fresh 12-byte `os.urandom` nonce. Unknown key id, a wrong-length nonce, `InvalidTag` or invalid UTF-8 all raise `UndecryptableError` with a fixed message and no chained cause. `Sealed` and `SecretBox` reprs show key ids and lengths only.
- `CredentialService`: a blank value means "unchanged" and writes no audit row. A new row gets `credential.set`. A replacement keeps the row id, uses a fresh nonce and the active key, and records `credential.replaced`. `remove` raises `NotFoundError` when nothing is stored, otherwise it records `credential.removed`. `metadata` catches only `UndecryptableError`. `reveal_for_internal_use` returns a `SecretStr`. Seal failures (`ConfigError`, `KeyError`, `ValueError`) become `CredentialWriteError` and nothing is written.
- `AIProviderService.update`: upserts the config and records `ai_config.updated` (`provider`, `model`, `base_url_set`). It then writes the AI key in a SAVEPOINT. Only `CredentialWriteError` and `SQLAlchemyError` are caught, which gives `key_status="failed"` while the config row is kept. Any other exception propagates.
- `ScanningPreferencesService`: returns the D-23 defaults with `customized=False` when no row exists. Updates audit `{"changed_fields": [...]}`.
- `SettingsOverviewService`: combines both credential metadata entries, the AI config and the scanning preferences.
- Every repository query filters by `organization_id`. A test with a second organization shows its credentials and preferences are invisible to the default organization's scope.

## Task Commits
1. Task 1 RED: `6413abc` test(01-06): add failing SecretBox AES-256-GCM tests
2. Task 1 GREEN: `42b069e` feat(01-06): implement SecretBox AES-256-GCM over the key ring
3. Task 2 RED: `3324060` test(01-06): add failing settings schema and service tests
4. Task 2 GREEN: `d347b55` feat(01-06): implement settings schemas, repositories and services

## Verification (actual output)
- `uv run pytest tests/unit/test_crypto.py -q`: 16 passed
- `uv run pytest tests/unit/test_settings_schemas.py tests/integration/test_settings_service.py -q`: 93 passed
- `bash platform/scripts/backend-gates.sh`: ruff clean, 54 files formatted, mypy strict found no issues in 52 files, alembic upgrade and check OK, **339 passed** (230 before this plan), EXIT=0. The one warning is the existing Starlette TestClient/httpx deprecation.

## TDD Gate Compliance
Both tasks have a `test(...)` RED commit followed by a `feat(...)` GREEN commit. RED was confirmed as collection errors because the modules did not exist yet. No refactor commits were needed.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Security] Pydantic ValidationError echoed the plaintext secret**
- Found during: Task 2 GREEN
- Issue: when `CredentialPut.value` was longer than 4096 characters, the `input` field in `ValidationError.errors()` held the raw secret. The plan 02 422 handler already emits only `loc` and `msg`, so the HTTP path was not exposed. Any code that logs `errors()` would have leaked the secret.
- Fix: a `mode="before"` model validator wraps `value` and `api_key` in `SecretStr` before field validation. Tests now check `str()`, `errors()` and `.json()` for the canary in both schemas.
- Files: `settings/schemas.py`, `tests/unit/test_settings_schemas.py`
- Commit: `d347b55`

**2. [Test correction] The unknown-key-id test assumed a suppressed `KeyError` context**
- Found during: Task 1 GREEN
- Issue: the implementation uses `dict.get`, so no `KeyError` is ever raised or chained. The test now asserts that there is no cause or visible context.
- Commit: `42b069e`

### Additional
- Added at the user's request: `.planning/QUICKREF.md`, a 3-4 line reference per frequently re-read backend file, so later agents can skip re-reading config, errors and services.

## Known Limitations / Notes for Plan 07
- Two concurrent first-time `put` calls for the same kind can race on `uq_credentials_organization_id_kind`. The loser gets an `IntegrityError`. Rows that already exist are locked `FOR UPDATE`. For a single-user MVP this is acceptable. Plan 07 may map the error to 409 or retry.
- Routes must call `AIProviderService.update` for the AI key and must not also call `CredentialService.put` (to avoid a double write and duplicate audit rows). `reveal_for_internal_use` must never be wired to a route.

## Known Stubs
None.

## Threat Flags
None. All new surface is covered by T-01-24..T-01-29 (mitigated as planned). No outbound calls were added, and `base_url` is validated only.

## Self-Check: PASSED
- All 7 created source/test files and QUICKREF.md exist.
- Commits 6413abc, 42b069e, 3324060 and d347b55 are present in `git log`.
