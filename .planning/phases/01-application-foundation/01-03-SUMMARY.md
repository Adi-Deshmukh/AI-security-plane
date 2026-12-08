---
phase: 01-application-foundation
plan: 03
subsystem: persistence
tags: [sqlalchemy, alembic, postgres, audit, advisory-lock, fixtures, tenant-scope]
requires: [01-01]
provides:
  - "aiscp.core.base: Base (naming convention), uuid_pk (uuid7), CreatedAtMixin, TimestampMixin, sql_in_list"
  - "aiscp.core.db: create_db_engine(url), get_engine(settings), dispose_engines(), SessionFactory, session_scope(), get_db()"
  - "aiscp.core.scope: Scope(organization_id, user_id), DEFAULT_ORGANIZATION_ID = 01970000-0000-7000-8000-000000000001"
  - "aiscp.identity.models: Organization, User, Membership, UserSession (table sessions), MembershipRole, SESSION_TOKEN_HASH_BYTES"
  - "aiscp.settings.models: Credential, AIProviderConfig, ScanningPreferences, CredentialKind, AIProvider, Severity, MAX_FILE_SIZE_KB_MIN/MAX"
  - "aiscp.audit: AuditEvent (metadata_ -> column metadata), AuditAction, AuditRepository.add, AuditService.record"
  - "aiscp.devtools.with_db_lock: TEST_DB_LOCK_KEY, resolve_test_database_url, TestDatabaseUrlError, MIGRATION_URL_VAR, main"
  - "migrations/versions/0001_foundation.py (revision '0001')"
  - "tests/fixtures_db.py: test_database_url, _test_db_lock, migrated_database, db_session, default_org_id; helpers run_alembic, alembic_config"
  - "platform/scripts/migrate.sh/.ps1; gates run create_all grep + alembic upgrade/check on aiscp_test"
affects: [01-04, 01-05, 01-06, 01-07, 01-08, 01-09, 01-10]
tech-stack:
  added: []
  patterns: [Alembic-only schema, TEXT + named CHECK enums, op.f() names in migrations, savepoint-per-test on real Postgres, session-held advisory lock, insert-only audit]
key-files:
  created:
    - platform/backend/alembic.ini
    - platform/backend/migrations/env.py
    - platform/backend/migrations/script.py.mako
    - platform/backend/migrations/versions/0001_foundation.py
    - platform/backend/src/aiscp/core/base.py
    - platform/backend/src/aiscp/core/db.py
    - platform/backend/src/aiscp/core/scope.py
    - platform/backend/src/aiscp/models.py
    - platform/backend/src/aiscp/identity/models.py
    - platform/backend/src/aiscp/settings/models.py
    - platform/backend/src/aiscp/audit/models.py
    - platform/backend/src/aiscp/audit/repository.py
    - platform/backend/src/aiscp/audit/service.py
    - platform/backend/src/aiscp/devtools/with_db_lock.py
    - platform/backend/tests/fixtures_db.py
    - platform/backend/tests/integration/conftest.py
    - platform/backend/tests/integration/test_migrations.py
    - platform/backend/tests/integration/test_audit.py
    - platform/backend/tests/unit/test_with_db_lock.py
    - platform/scripts/migrate.sh
    - platform/scripts/migrate.ps1
  modified:
    - platform/backend/tests/conftest.py
    - platform/scripts/backend-gates.sh
    - platform/scripts/backend-gates.ps1
decisions:
  - "The sessions table is mapped as identity.models.UserSession so the name does not clash with sqlalchemy.orm.Session."
  - "Migration 0001 wraps every explicit constraint/index name in op.f(). Without it, the ck naming convention (which contains %(constraint_name)s) double-prefixes CHECK names, and alembic check cannot see the difference."
  - "Engines are cached per URL in a lock-protected dict, because Settings (a pydantic model) is not hashable. dispose_engines() clears the cache."
  - "env.py does not call fileConfig, so Alembic never installs a logging setup that bypasses aiscp's redaction pipeline. Offline (--sql) mode is refused."
  - "audit_events.actor_user_id has no FK, so audit history survives user deletion. updated_by columns use FK users ON DELETE SET NULL."
  - "AuditService.record accepts a Scope as organization_id; the scope's user then becomes the default actor."
  - "The URL guard lives in aiscp.devtools.with_db_lock.resolve_test_database_url and is shared by the fixtures, the lock helper and the gates (single implementation)."
metrics:
  duration: "~40 min"
  completed: 2026-12-08
  tasks: 2
  files: 24
---

# Phase 1 Plan 03: Database foundation, migration 0001, audit service and DB test fixtures Summary

The whole Phase 1 schema now exists in one place. There is a sync SQLAlchemy 2.1 engine (`hide_parameters=True`, `pool_pre_ping=True`), a declarative base with a fixed constraint naming convention, and models for identity, settings and audit. A single hand-written Alembic migration creates all eight tables, seeds the one `Default` organization, and installs triggers that make `audit_events` append-only (UPDATE, DELETE and TRUNCATE are rejected). `AuditService.record` refuses unknown actions and any metadata key that looks like a secret. Integration tests run against the real `aiscp_test` database. One pytest session holds an advisory lock while it resets and migrates that database, and both gate scripts now run `alembic check` under the same lock.

## Tasks

| Task | Name | Commit |
|------|------|--------|
| 1 | Engine, base, models, migration 0001, migrate scripts | 314eca0 |
| 2 (RED) | Failing fixtures plugin, migration/lock/audit tests | ad3119e |
| 2 (GREEN) | AuditService, with_db_lock helper, alembic-check gate | da6296a |

## Verification (actual results)

- **Task 1 verify** (`migrate.sh` → `alembic check` → no `create_all` in src): printed `No new upgrade operations detected.` and `VERIFY_OK`.
- **Dev DB inspected with psql:**
  - It has all eight tables plus `alembic_version`.
  - It has one organizations row, `01970000-0000-7000-8000-000000000001|Default`.
  - Every CHECK name appears exactly once (e.g. `ck_memberships_role`).
  - The indexes are `uq_users_lower_email ON users (lower(email))` and `ix_audit_events_organization_id_created_at (organization_id, created_at DESC)`.
  - Triggers `audit_events_append_only` and `audit_events_no_truncate` are present.
  - The ORM-rendered constraint names match the DB names one for one.
- **RED:** pytest failed at plugin load with `ModuleNotFoundError: No module named 'aiscp.devtools.with_db_lock'`.
- **GREEN, Task 2 verify:**
  - `pytest tests/integration -x -q -m db` gave 37 passed.
  - `timeout 600 pytest -q` (all packages in one session) gave 160 passed in about 14 s, with no lock hang.
  - The conftest grep checks returned 0 stray definitions and exactly 1 `pytest_plugins` line.
  - `bash platform/scripts/backend-gates.sh` exited 0.
- **Final gates after adding the unit guard tests:**
  - `backend-gates.sh` exited 0: ruff clean, 39 files formatted, mypy strict found no issues in 37 files, `No new upgrade operations detected.`, and **168 passed**.
  - `backend-gates.ps1` (Windows PowerShell 5.1) exited 0, also with `No new upgrade operations detected.`
- The only warning left is the third-party `StarletteDeprecationWarning` that 01-02 already noted.

## Deviations from Plan

1. **[Rule 1 - Bug] CHECK constraint names were double-prefixed.** Alembic applies the target metadata's naming convention. With `%(constraint_name)s` in the `ck` template, an explicit `ck_x_y` became `ck_x_ck_x_y`. `alembic check` does not compare CHECK constraints, so it would not have caught this. Fix: every name in 0001 is wrapped in `op.f()`. I confirmed the names via `pg_constraint`. Commit 314eca0.
2. **[Rule 2 - Security] A TRUNCATE trigger was added.** Row-level triggers do not fire on TRUNCATE, so a statement-level `audit_events_no_truncate` trigger now blocks it too. Test `test_audit_events_are_append_only[TRUNCATE ...]`. Commit 314eca0.
3. **[Rule 2] Extra hardening beyond the plan:**
   - A CHECK `octet_length(token_hash) = 32` on sessions.
   - The metadata-key rejection is recursive, covering nested dicts and lists.
   - The rejection message names the key path, never the value (tested).
   - `migrate.sh/.ps1` unset `AISCP_MIGRATION_DATABASE_URL`, so a leftover test override cannot redirect a dev migration.
4. **[Rule 3 - Blocking] Lock-helper exit-code test.** The pytest session already holds `TEST_DB_LOCK_KEY`. A `python -m aiscp.devtools.with_db_lock -- ... exit 3` child would therefore block forever, so the planned subprocess test cannot work as written. I split it into two tests:
   - a `python -m` test that the helper **blocks** while the session lock is held (it is killed after 8 s);
   - a subprocess test that runs `main([...], lock_key=TEST_DB_LOCK_KEY + 1)` and checks that exit code 3 propagates.

   `main` gained a keyword-only `lock_key` parameter, which the CLI does not expose. The gates exercise the default-key path for real.
5. **Additions:**
   - `tests/unit/test_with_db_lock.py` (8 tests): a missing URL names the variable, non-`_test` databases are refused without echoing the password, the env file is a fallback source, and usage errors exit 2. This file is not in the plan's file list.
   - The gates also grep `src/` for `create_all` (T-01-16).
   - `dispose_engines()` in `core/db.py`.
6. **Note on python-dotenv:** `with_db_lock` imports `dotenv_values`. python-dotenv is a transitive dependency of pydantic-settings, as the plan states. I did not add it to `pyproject.toml` (no package installs were run).

## Known Stubs

None.

## Threat Flags

None beyond the plan's register.
- **T-01-11:** covered by the trigger plus the add-only repository, and tested.
- **T-01-12:** covered by metadata-key rejection, and tested.
- **T-01-13:** covered by `hide_parameters`, by reading the URL only through SecretStr or env, and by the fact that it is never printed (tested in the unit guard tests).
- **T-01-14:** covered by an introspection test over `Base.metadata` cross-checked with `information_schema`.
- **T-01-15:** covered by the `_test` guard, which is tested.
- **T-01-16:** covered by `alembic check` and the `create_all` grep in the gates.
- **T-01-16a:** covered by the session-held advisory lock and the lock-wrapped gate steps, and tested.

## STATE concern verified

"Postgres 18 image volume path" was already verified in 01-01 (the volume is at `/var/lib/postgresql`, PGDATA `/var/lib/postgresql/18/docker`). This plan ran all migrations against that running container without issue.

## Self-Check: PASSED

All files listed above exist. Commits 314eca0, ad3119e and da6296a are on `feat/mvp-foundation`.
