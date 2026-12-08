#!/usr/bin/env bash
# Frontend quality gates. Exits non-zero on the first failure.
# Usage:  bash platform/scripts/frontend-gates.sh
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$script_dir/../frontend"

npm run lint
npm run typecheck
npm run test

# UI-SPEC typography allows weights 400 and 600 only.
if grep -rn "font-medium" src; then
  echo "font-medium found in src/: use font-semibold or font-normal (UI-SPEC typography)" >&2
  exit 1
fi
