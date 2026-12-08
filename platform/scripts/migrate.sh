#!/usr/bin/env bash
# Apply all Alembic migrations to the development database (AISCP_DATABASE_URL).
# Usage:  bash platform/scripts/migrate.sh
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=dev-env.sh
source "$script_dir/dev-env.sh"
cd "$script_dir/../backend"

# Never let a leftover test override redirect the dev migration.
unset AISCP_MIGRATION_DATABASE_URL
uv run alembic upgrade head
