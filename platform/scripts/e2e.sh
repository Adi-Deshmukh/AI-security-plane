#!/usr/bin/env bash
# Full-stack end-to-end run against an isolated database (D-35).
#
#   1. start Postgres and ensure aiscp_e2e exists (db-up.sh)
#   2. reset aiscp_e2e: alembic downgrade base + upgrade head (refuses names not ending in _e2e)
#   3. create the admin non-interactively with a random password generated in memory
#   4. start uvicorn (127.0.0.1:8000) and a production Next build (localhost:3000)
#   5. wait for /api/v1/health/ready THROUGH the Next proxy, run smoke-proxy.mjs, then Playwright
#   6. stop both servers on exit, whatever happened
#
# The admin password is never written to disk or printed; it reaches child processes only via
# stdin (create-admin) or a per-command environment variable (smoke check, Playwright).
# The e2e database URL is resolved by aiscp.devtools.with_e2e_db and never printed.
#
# Usage:  bash platform/scripts/e2e.sh
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
platform_dir="$(cd "$script_dir/.." && pwd)"
backend_dir="$platform_dir/backend"
frontend_dir="$platform_dir/frontend"
# shellcheck source=dev-env.sh
source "$script_dir/dev-env.sh"

E2E_EMAIL="e2e-admin@aiscp.example"
BASE_URL="http://localhost:3000"
BACKEND_PORT=8000
FRONTEND_PORT=3000
READY_TIMEOUT_SECONDS=90

log_dir="$(mktemp -d)"
native_path() {
  if command -v cygpath >/dev/null 2>&1; then
    cygpath -m "$1"
  else
    printf '%s' "$1"
  fi
}
fixtures_dir="$log_dir/fixtures"
work_dir="$log_dir/work"
scan_workdir="$log_dir/scan-work"
mkdir -p "$fixtures_dir" "$work_dir" "$scan_workdir"
fixtures_dir_native="$(native_path "$fixtures_dir")"
work_dir_native="$(native_path "$work_dir")"
scan_workdir_native="$(native_path "$scan_workdir")"
backend_pid=""
worker_pid=""
frontend_pid=""

say() { printf '[e2e] %s\n' "$*"; }

# Exit 0 if something accepts TCP connections on localhost:$1 (IPv4 or IPv6).
port_open() {
  node -e '
    const net = require("node:net");
    const port = Number(process.argv[1]);
    let pending = 2, open = false;
    for (const host of ["127.0.0.1", "::1"]) {
      const s = net.connect({ host, port, timeout: 1000 });
      const done = (ok) => { open ||= ok; s.destroy(); if (--pending === 0) process.exit(open ? 0 : 1); };
      s.once("connect", () => done(true));
      s.once("error", () => done(false));
      s.once("timeout", () => done(false));
    }
  ' "$1"
}

# Stop a background process and all of its children.
stop_tree() {
  local pid="$1" name="$2"
  if [ -z "$pid" ] || ! kill -0 "$pid" 2>/dev/null; then
    return 0
  fi
  say "stopping $name"
  if [ -r "/proc/$pid/winpid" ]; then
    # Git Bash on Windows: kill the native process tree (uv -> python, node -> next workers).
    local winpid
    winpid="$(cat "/proc/$pid/winpid")"
    if ! taskkill //PID "$winpid" //T //F >/dev/null; then
      say "warning: taskkill failed for $name (pid $winpid)"
    fi
  else
    if ! pkill -TERM -P "$pid"; then
      say "note: $name had no child processes to signal"
    fi
    if ! kill -TERM "$pid" 2>/dev/null; then
      say "note: $name already exited"
    fi
  fi
  local rc=0
  # A killed server exits non-zero by design; that status is not a test result.
  wait "$pid" 2>/dev/null || rc=$?
  say "$name stopped (status $rc)"
}

dump_logs() {
  for name in backend worker frontend; do
    if [ -s "$log_dir/$name.log" ]; then
      say "last lines of the $name log:"
      tail -n 50 "$log_dir/$name.log" | sed -E \
        -e 's/gh[pousr]_[A-Za-z0-9_]{10,}/[REDACTED]/g' \
        -e 's/github_pat_[A-Za-z0-9_]{10,}/[REDACTED]/g' \
        -e 's/sk-[A-Za-z0-9_-]{12,}/[REDACTED]/g' \
        -e 's/(AKIA|ASIA)[A-Z0-9]{16}/[REDACTED]/g' \
        -e 's/(Bearer|token) [A-Za-z0-9._-]+/\1 [REDACTED]/gi'
    fi
  done
}

cleanup() {
  local status=$?
  set +e
  stop_tree "$frontend_pid" "next start"
  stop_tree "$worker_pid" "worker"
  stop_tree "$backend_pid" "uvicorn"
  for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
    if port_open "$port"; then
      say "error: port $port is still in use after shutdown; stop that process manually"
      status=1
    fi
  done
  if [ "$status" -ne 0 ]; then
    dump_logs
    say "FAILED (exit $status)"
  else
    say "PASSED"
  fi
  rm -rf "$log_dir"
  exit "$status"
}
trap cleanup EXIT

# The script owns both servers: refuse to start if anything already listens on their ports.
for port in "$BACKEND_PORT" "$FRONTEND_PORT"; do
  if port_open "$port"; then
    say "error: port $port is already in use; stop the running server first"
    exit 1
  fi
done

say "starting Postgres"
bash "$script_dir/db-up.sh"

cd "$backend_dir"
with_e2e_db=(uv run python -m aiscp.devtools.with_e2e_db --)

say "resetting the aiscp_e2e database (downgrade base, upgrade head)"
"${with_e2e_db[@]}" python -m aiscp.devtools.e2e_scan_fixture reset-audit
"${with_e2e_db[@]}" python -m alembic downgrade base
"${with_e2e_db[@]}" python -m alembic upgrade head

say "creating the e2e admin ($E2E_EMAIL) with a generated password"
admin_password="$(node -e 'process.stdout.write(require("node:crypto").randomBytes(18).toString("base64url"))')"
if [ "${#admin_password}" -ne 24 ]; then
  say "error: password generation failed"
  exit 1
fi
printf '%s\n' "$admin_password" |
  "${with_e2e_db[@]}" python -m aiscp.cli create-admin --email "$E2E_EMAIL" --password-stdin

say "seeding e2e scan fixture repository"
fixture_json="$("${with_e2e_db[@]}" python -m aiscp.devtools.e2e_scan_fixture init \
  --fixtures-dir "$fixtures_dir_native" --work-dir "$work_dir_native")"
e2e_repository_id="$(node -e 'process.stdout.write(JSON.parse(process.argv[1]).repository_id)' "$fixture_json")"
py_exe="$(uv run python -c 'import sys; print(sys.executable)')"
fixture_cmd_json="$(node -e 'process.stdout.write(JSON.stringify(process.argv.slice(1)))' \
  "$py_exe" -m aiscp.devtools.e2e_scan_fixture advance --work-dir "$work_dir_native")"
fixture_cmd2_json="$(node -e 'process.stdout.write(JSON.stringify(process.argv.slice(1)))' \
  "$py_exe" -m aiscp.devtools.e2e_scan_fixture advance-remediation --work-dir "$work_dir_native")"

say "starting uvicorn on 127.0.0.1:$BACKEND_PORT (log: backend.log)"
"${with_e2e_db[@]}" python -m uvicorn aiscp.main:create_app --factory \
  --host 127.0.0.1 --port "$BACKEND_PORT" --no-access-log >"$log_dir/backend.log" 2>&1 &
backend_pid=$!

say "starting scan worker (log: worker.log)"
AISCP_SCAN_CLONE_SOURCE_OVERRIDE_DIR="$fixtures_dir_native" \
  AISCP_SCAN_WORKDIR_ROOT="$scan_workdir_native" \
  AISCP_SCAN_TEST_HOLD_SECONDS=8 \
  AISCP_REMEDIATION_TEST_FAKE_LLM=true \
  "${with_e2e_db[@]}" python -m aiscp.cli worker >"$log_dir/worker.log" 2>&1 &
worker_pid=$!

worker_deadline=$((SECONDS + READY_TIMEOUT_SECONDS))
until [ -f "$log_dir/worker.log" ] && grep -q "worker.started" "$log_dir/worker.log"; do
  if ! kill -0 "$worker_pid" 2>/dev/null; then
    say "error: worker exited during startup"
    exit 1
  fi
  if [ "$SECONDS" -ge "$worker_deadline" ]; then
    say "error: worker did not log worker.started within ${READY_TIMEOUT_SECONDS}s"
    exit 1
  fi
  sleep 0.5
done
say "worker is ready"

cd "$frontend_dir"
say "building the frontend (next build)"
npm run build >"$log_dir/frontend-build.log" 2>&1 || {
  status=$?
  tail -n 60 "$log_dir/frontend-build.log"
  exit "$status"
}

say "starting next start on localhost:$FRONTEND_PORT (log: frontend.log)"
node node_modules/next/dist/bin/next start -p "$FRONTEND_PORT" >"$log_dir/frontend.log" 2>&1 &
frontend_pid=$!

say "waiting for $BASE_URL/api/v1/health/ready (timeout ${READY_TIMEOUT_SECONDS}s)"
deadline=$((SECONDS + READY_TIMEOUT_SECONDS))
until curl -fsS -o /dev/null --max-time 5 "$BASE_URL/api/v1/health/ready" 2>/dev/null; do
  if ! kill -0 "$backend_pid" 2>/dev/null; then
    say "error: uvicorn exited during startup"
    exit 1
  fi
  if ! kill -0 "$frontend_pid" 2>/dev/null; then
    say "error: next start exited during startup"
    exit 1
  fi
  if [ "$SECONDS" -ge "$deadline" ]; then
    say "error: stack not ready after ${READY_TIMEOUT_SECONDS}s"
    exit 1
  fi
  sleep 1
done
say "stack is ready"

say "running the same-origin proxy smoke check"
AISCP_SMOKE_PASSWORD="$admin_password" node "$script_dir/smoke-proxy.mjs" "$BASE_URL" "$E2E_EMAIL"

say "running Playwright"
AISCP_E2E_BASE_URL="$BASE_URL" \
  AISCP_E2E_EMAIL="$E2E_EMAIL" \
  AISCP_E2E_PASSWORD="$admin_password" \
  AISCP_E2E_FIXTURE_CMD="$fixture_cmd_json" \
  AISCP_E2E_FIXTURE_WORK_DIR="$work_dir_native" \
  AISCP_E2E_REPOSITORY_ID="$e2e_repository_id" \
  npx playwright test e2e/scans-findings.spec.ts
AISCP_E2E_BASE_URL="$BASE_URL" \
  AISCP_E2E_EMAIL="$E2E_EMAIL" \
  AISCP_E2E_PASSWORD="$admin_password" \
  AISCP_E2E_REPOSITORY_ID="$e2e_repository_id" \
  AISCP_E2E_FIXTURE_CMD2="$fixture_cmd2_json" \
  AISCP_E2E_FIXTURE_WORK_DIR="$work_dir_native" \
  npx playwright test e2e/remediation.spec.ts
AISCP_E2E_BASE_URL="$BASE_URL" \
  AISCP_E2E_EMAIL="$E2E_EMAIL" \
  AISCP_E2E_PASSWORD="$admin_password" \
  npx playwright test e2e/auth-settings.spec.ts
