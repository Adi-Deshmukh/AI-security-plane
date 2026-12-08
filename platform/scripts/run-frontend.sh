#!/usr/bin/env bash
# Run the Next.js frontend dev server on http://localhost:3000.
# /api/* is proxied to the backend (AISCP_BACKEND_URL, default http://127.0.0.1:8000).
# Usage:  bash platform/scripts/run-frontend.sh
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$script_dir/../frontend"

exec npm run dev -- --port 3000
