#!/usr/bin/env bash
# Backend quality gates. Exits non-zero on the first failure.
# Usage:  bash platform/scripts/backend-gates.sh
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=dev-env.sh
source "$script_dir/dev-env.sh"
cd "$script_dir/../backend"

uv run ruff check .
uv run ruff format --check .
uv run mypy src tests

# Schema changes go through Alembic only.
if grep -rn 'create_all' src; then
  echo "create_all found in src/: the schema must change through Alembic migrations only" >&2
  exit 1
fi

# Migrate aiscp_test and check models vs schema for drift, holding the shared test-DB advisory
# lock so concurrent gate/test runs cannot interleave. The URL is resolved by the same code the
# test fixtures use (it must name a *_test database) and is never printed.
AISCP_MIGRATION_DATABASE_URL="$(uv run python -c 'from aiscp.devtools.with_db_lock import resolve_test_database_url; print(resolve_test_database_url())')"
export AISCP_MIGRATION_DATABASE_URL
uv run python -m aiscp.devtools.with_db_lock -- uv run alembic upgrade head
uv run python -m aiscp.devtools.with_db_lock -- uv run alembic check
unset AISCP_MIGRATION_DATABASE_URL

uv run pytest
