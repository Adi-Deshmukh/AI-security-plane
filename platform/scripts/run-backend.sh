#!/usr/bin/env bash
# Migrate the development database and run the FastAPI backend on 127.0.0.1:8000.
# Usage:  bash platform/scripts/run-backend.sh   (Postgres must be up: bash platform/scripts/db-up.sh)
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=dev-env.sh
source "$script_dir/dev-env.sh"
cd "$script_dir/../backend"

# Never let a leftover test override redirect the dev migration.
unset AISCP_MIGRATION_DATABASE_URL
uv run alembic upgrade head

exec uv run uvicorn aiscp.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
