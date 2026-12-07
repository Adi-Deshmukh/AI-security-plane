#!/usr/bin/env bash
# Start the local Postgres 18 container and ensure the dev, test and e2e databases exist.
# Usage:  bash platform/scripts/db-up.sh
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
platform_dir="$(cd "$script_dir/.." && pwd)"
# shellcheck source=dev-env.sh
source "$script_dir/dev-env.sh"

if [ ! -f "$AISCP_ENV_FILE" ]; then
  echo "error: env file not found at AISCP_ENV_FILE=$AISCP_ENV_FILE" >&2
  echo "Create it from platform/backend/.env.example (see platform/README.md). It is never generated automatically." >&2
  exit 1
fi

compose=(docker compose -f "$platform_dir/compose.yaml" --env-file "$AISCP_ENV_FILE")

"${compose[@]}" up -d --wait

# The init script only runs on a fresh volume, so ensure the extra databases idempotently.
# Runs inside the container with its own env: no credentials on the host command line.
for db in aiscp_test aiscp_e2e; do
  exists="$("${compose[@]}" exec -T postgres sh -c \
    "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -v ON_ERROR_STOP=1 -tAc \"SELECT 1 FROM pg_database WHERE datname='$db'\"")"
  if [ "$exists" != "1" ]; then
    "${compose[@]}" exec -T postgres sh -c \
      "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -v ON_ERROR_STOP=1 -c 'CREATE DATABASE $db'"
    echo "created database $db"
  else
    echo "database $db already exists"
  fi
done

echo "postgres is up on $("${compose[@]}" port postgres 5432)"
