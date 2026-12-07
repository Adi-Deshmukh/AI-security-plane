---
phase: 01-application-foundation
plan: 01
subsystem: platform-foundation
tags: [compose, postgres, uv, config, pydantic-settings, cli, quality-gates]
requires: []
provides:
  - "platform/compose.yaml (postgres:18, 127.0.0.1:5432, volume aiscp_pgdata)"
  - "aiscp.core.config: Settings, KeyRing, parse_key_ring, ConfigError, load_settings, get_settings"
  - "aiscp CLI with subparser registry (REGISTRARS) and check-config"
  - "platform/scripts: dev-env, db-up, backend-gates (bash + PowerShell)"
  - "tests/conftest.py fixtures clean_env, valid_env, generate_key_b64()"
affects: [01-02, 01-03, 01-04, 01-05, 01-06, 01-07, 01-08, 01-09, 01-10]
tech-stack:
  added: [fastapi 0.165.2, uvicorn 0.56.0, pydantic 2.14.4, pydantic-settings 2.16.4, sqlalchemy 2.1.10, psycopg 3.3.9, alembic, argon2-cffi, cryptography, structlog 26.1.0, httpx 0.29.0, pytest 9.2.0, ruff 0.17.6, mypy 2.4.1, time-machine 3.6.0]
  patterns: [fail-fast settings, value-free error messages, venv outside OneDrive, env file outside repo]
key-files:
  created:
    - platform/compose.yaml
    - platform/infra/postgres/init/01-create-databases.sh
    - platform/scripts/dev-env.sh
    - platform/scripts/dev-env.ps1
    - platform/scripts/db-up.sh
    - platform/scripts/db-up.ps1
    - platform/scripts/backend-gates.sh
    - platform/scripts/backend-gates.ps1
    - platform/README.md
    - platform/backend/pyproject.toml
    - platform/backend/uv.lock
    - platform/backend/.python-version
    - platform/backend/.env.example
    - platform/backend/src/aiscp/__init__.py
    - platform/backend/src/aiscp/core/__init__.py
    - platform/backend/src/aiscp/core/config.py
    - platform/backend/src/aiscp/cli.py
    - platform/backend/tests/__init__.py
    - platform/backend/tests/unit/__init__.py
    - platform/backend/tests/conftest.py
    - platform/backend/tests/unit/test_config.py
  modified: []
decisions:
  - "Postgres volume mounted at /var/lib/postgresql (verified from the postgres:18 image: VOLUME /var/lib/postgresql, PGDATA=/var/lib/postgresql/18/docker); volume pinned with explicit name aiscp_pgdata"
  - "Ruff PLW1514 is preview-only in ruff 0.17.6: enabled via preview=true + explicit-preview-rules=true so only explicitly selected preview rules activate"
  - "Ruff S105/S106 ignored under tests/** (fake secrets in fixtures), alongside S101"
  - "Cross-field checks (active key in ring, session secret vs keys, production cookie) are field validators using info.data so errors carry the right AISCP_* name"
  - "pydantic-settings SettingsError is also mapped to ConfigError (message has field name only)"
metrics:
  duration: "~25 min"
  completed: 2026-12-08
  tasks: 2
  files: 21
---

# Phase 1 Plan 01: Workspace, Postgres and fail-fast config Summary

This plan sets up the workspace skeleton. Postgres 18 runs via compose on loopback only, with `aiscp`, `aiscp_test` and `aiscp_e2e` databases created idempotently. The `aiscp` backend package is managed by uv, and its venv lives in `~/.venvs/aiscp`, outside OneDrive. Configuration is typed and fails fast: errors name the setting and never include its value. An `aiscp check-config` CLI command checks the config, and one script runs all backend quality gates.

## Tasks

| Task | Name | Commit |
|------|------|--------|
| 1 | Compose Postgres, dev scripts, backend scaffold, gate scripts | cd99437 |
| 2 (RED) | Failing config tests | a32c988 |
| 2 (GREEN) | Settings/KeyRing/ConfigError/load_settings + CLI | 3fa92c3 |

## Verification (actual results)

- Task 1 verify command printed `VERIFY_OK`:
  - `db-up.sh` brings the container to healthy.
  - `port postgres 5432` prints `127.0.0.1:5432`.
  - Both `aiscp_test` and `aiscp_e2e` exist (count = 2).
  - There is no `platform/backend/.venv`.
  - git tracks no env files.
- I exercised the `db-up.sh` create branch by dropping the empty `aiscp_e2e` and re-running: it printed `created database aiscp_e2e`. A further re-run reported both databases as already existing.
- Task 2 tests: `pytest tests/unit/test_config.py` gives 36 passed. `uv run aiscp check-config` against the real env file printed `configuration OK` and exited 0. With `AISCP_ENV_FILE=/nonexistent` it exited 2 and named `AISCP_ENV_FILE`.
- `bash platform/scripts/backend-gates.sh` exited 0:
  - ruff check is clean.
  - ruff format --check is clean.
  - mypy strict reports no issues in 8 source files.
  - pytest gives 36 passed.
- The gate script also correctly failed (exit 1) on an import-order violation before that was fixed.

## Deviations from Plan

1. **[Rule 1 - Bug] Volume name prefix.** Compose prefixed the named volume, producing `aiscp_aiscp_pgdata`. I added `name: aiscp_pgdata` so it matches the plan. I removed the empty volume this run had just created and brought the container back up. Commit cd99437.
2. **[Rule 3 - Blocking] `argparse._SubParsersAction[...]` is not subscriptable at runtime.** The fix uses PEP 695 `type` aliases in `cli.py`. Commit 3fa92c3.
3. **[Coordinator note] Ruff config.** I added S105/S106 to the test per-file-ignores. PLW1514 turned out to be preview-only: ruff warned "has no effect because preview is not enabled". I enabled `preview = true` together with `explicit-preview-rules = true`. Commit 3fa92c3.
4. **Additions.** I added `tests/__init__.py` and `tests/unit/__init__.py` so tests can import `tests.conftest.generate_key_b64`. I also dropped `readme` from `pyproject.toml`, because it would have pointed outside the project root.

## Known Stubs

None. The README marks the frontend, migrations, server and create-admin as "Planned".

## Threat Flags

None beyond the plan's threat model. T-01-01 through T-01-04 are mitigated and tested. T-01-SC is covered by the committed `uv.lock`.

## Self-Check: PASSED

All files listed above exist, and commits cd99437, a32c988 and 3fa92c3 are present on `feat/mvp-foundation`.
