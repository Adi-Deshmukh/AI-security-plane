# Phase 04 Deferred Items

Out-of-scope discoveries logged by executors (not fixed by the plan that found them).

## From 04-01

- **Pre-existing `ruff format --check` failure** in `platform/backend/src/aiscp/scanner/rules/secrets.py` (around line 160, the slack_token `examples=` tuple). Last touched by commit `82ac61c`, not by Phase 4. Because `backend-gates.sh` runs `ruff format --check .` before the remaining steps, the script exits 1 at that step. Every other gate step was run manually for 04-01 and passed (ruff check, mypy src tests, create_all grep, alembic upgrade head + check, full pytest: 1309 passed). Fix: `uv run ruff format src/aiscp/scanner/rules/secrets.py` in a separate commit.
