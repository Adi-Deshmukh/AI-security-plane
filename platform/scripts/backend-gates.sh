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
uv run pytest
