#!/usr/bin/env bash
# Run the AI Security Control Plane background scan worker.
# The worker MUST run as a separate process from the FastAPI server; repository scans never execute inside uvicorn.
# Migrations are handled by run-backend.sh; this script refuses to start if migrations are behind head.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=dev-env.sh
source "$script_dir/dev-env.sh"
cd "$script_dir/../backend"

# Never let a leftover test override redirect the dev connection.
unset AISCP_MIGRATION_DATABASE_URL

exec uv run python -m aiscp.cli worker "$@"
