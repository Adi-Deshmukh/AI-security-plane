---
phase: 01-application-foundation
plan: 10
subsystem: platform (e2e, scripts, docs)
tags: [e2e, playwright, canary, proxy-smoke, cli, adr, docs]
status: awaiting-operator-verification
requires:
  - phase: 01-04
    provides: aiscp create-admin, AdminBootstrapService
  - phase: 01-07
    provides: /api/v1/settings write-only API, canary test suite
  - phase: 01-08
    provides: Next.js shell, /api rewrite, approved package list incl. @playwright/test 1.65
  - phase: 01-09
    provides: Settings page and dashboard Configuration card
provides:
  - aiscp create-admin --password-stdin (automation-safe admin creation)
  - run-backend / run-frontend scripts (bash + PowerShell)
  - smoke-proxy.mjs same-origin API smoke check through the Next rewrite
  - one-command full-stack e2e (e2e.sh / e2e.ps1) on the isolated aiscp_e2e database
  - Playwright E2E with DOM / response-body / web-storage canary (SET-05)
  - ADRs 0001-0005, docs/ARCHITECTURE_DECISIONS.md, updated platform README
affects: [phase-02]
tech-stack:
  added: ["@playwright/test ~1.65.2 (devDependency, Chromium headless shell)"]
  patterns:
    - "Secrets for automation travel via stdin or per-command env, never argv or files"
    - "DB-URL-injecting runner (with_e2e_db) refuses names not ending in _e2e"
    - "Test scripts own server lifecycle: refuse busy ports, kill process trees on exit, fail if ports stay busy"
key-files:
  created:
    - platform/scripts/run-backend.sh
    - platform/scripts/run-backend.ps1
    - platform/scripts/run-frontend.sh
    - platform/scripts/run-frontend.ps1
    - platform/scripts/smoke-proxy.mjs
    - platform/scripts/e2e.sh
    - platform/scripts/e2e.ps1
    - platform/backend/src/aiscp/devtools/with_e2e_db.py
    - platform/backend/tests/unit/test_with_e2e_db.py
    - platform/frontend/playwright.config.ts
    - platform/frontend/e2e/auth-settings.spec.ts
    - docs/adr/README.md
    - docs/adr/0001-pat-instead-of-github-app.md
    - docs/adr/0002-secret-encryption-and-key-management.md
    - docs/adr/0003-session-auth-and-csrf.md
    - docs/adr/0004-sync-sqlalchemy-psycopg3.md
    - docs/adr/0005-seeded-organization-tenancy.md
    - docs/ARCHITECTURE_DECISIONS.md
  modified:
    - platform/backend/src/aiscp/cli.py
    - platform/backend/tests/integration/test_create_admin.py
    - platform/frontend/package.json
    - platform/frontend/package-lock.json
    - platform/frontend/eslint.config.mjs
    - platform/frontend/.gitignore
    - platform/scripts/db-up.ps1
    - platform/README.md
key-decisions:
  - "create-admin --password-stdin reads exactly one stdin line and strips only the line terminator; the create-admin subparser sets allow_abbrev=False so '--password' can never prefix-match"
  - "E2E DB URL is never handled by shell scripts: aiscp.devtools.with_e2e_db resolves it (explicit AISCP_E2E_DATABASE_URL, else test URL with _test -> _e2e), refuses non-_e2e names and injects AISCP_DATABASE_URL + AISCP_MIGRATION_DATABASE_URL into the child only"
  - "E2E admin email is e2e-admin@aiscp.example (plan said aiscp.local; .local is a special-use domain rejected by email validation)"
  - "Session cookie stays aiscp_session (not __Host-); verified HttpOnly + SameSite=Lax in real Chromium over http://localhost"
metrics:
  duration: ~75 min
  completed: 2026-12-08
  tasks: 2 of 3 (Task 3 awaiting operator verification)
  tests: backend 483 passed (up from 458), frontend 83 passed, Playwright 1 passed, smoke 11/11
---

# Phase 1 Plan 10: Walking-skeleton E2E, run scripts and ADRs Summary

The full stack is now proven end to end by one command. `bash platform/scripts/e2e.sh` resets an isolated `aiscp_e2e` database and creates the admin with an in-memory password through `create-admin --password-stdin`. It starts uvicorn and a production Next build, then drives the API through the Next `/api` rewrite (11-step smoke check). Finally Playwright runs a real Chromium session that checks the secret canaries never appear in any response body, the DOM or web storage. ADRs 0001-0005 and an honest README document the result. **Task 3 (operator walkthrough) is awaiting operator verification. The plan is not complete.**

## Tasks

| # | Task | Status | Commits |
|---|------|--------|---------|
| 1 | Non-interactive admin creation, run scripts, proxy smoke check | Done | `8f28cc7` (RED tests), `72d71c3` (GREEN) |
| 2 | Playwright E2E, one-command e2e script, ADRs and docs | Done | `fba21d4` (E2E + scripts), `0fa540c` (ADRs + README) |
| 3 | Operator walkthrough of the running stack (checkpoint:human-verify, blocking) | **Awaiting operator verification** | - |

## Verification evidence (actual command output)

- Task 1 verify: `uv run pytest tests/integration/test_create_admin.py -x -q`: `30 passed`. `node --check ../scripts/smoke-proxy.mjs`: ok. The RED run before implementation had 11 failed and 19 passed.
- `bash platform/scripts/backend-gates.sh`: exit 0. ruff "All checks passed!", "75 files already formatted", mypy "Success: no issues found in 73 source files", `483 passed, 1 warning` (pre-existing Starlette `httpx` TestClient deprecation warning).
- `bash platform/scripts/frontend-gates.sh`: exit 0. `Test Files 14 passed (14)`, `Tests 83 passed (83)`.
- `bash platform/scripts/e2e.sh`: exit 0 (final run), and also exit 0 on the prior run:
  ```
  PASS  GET /api/v1/health/live = 200
  PASS  GET /api/v1/health/ready = 200 ready
  PASS  GET /api/v1/settings without cookie = 401 problem+json
  PASS  POST /api/v1/auth/login = 200 with Set-Cookie
  PASS  GET /api/v1/auth/me = admin email
  PASS  PUT github_pat without X-CSRF-Token = 403
  PASS  PUT github_pat with X-CSRF-Token = 200 configured
  PASS  GET /api/v1/settings body lacks the canary
  PASS  DELETE github_pat = 204
  PASS  POST /api/v1/auth/logout = 204
  PASS  GET /api/v1/auth/me with the old session cookie = 401 (revoked)
  smoke-proxy: all 11 steps passed via http://localhost:3000/api
  ✓  1 [chromium] › e2e\auth-settings.spec.ts › login, settings round trip with DOM canary, logout and lockout
  1 passed
  [e2e] PASSED
  ```
- `powershell -File platform/scripts/e2e.ps1`: exit 0 (smoke 11/11, Playwright 1 passed, `[e2e] PASSED`).
- `test -f docs/adr/0005-seeded-organization-tenancy.md`: ok. No `.env` files are tracked (`git ls-files` check is empty).
- After every e2e run, nothing listens on ports 3000 or 8000 (`netstat -ano` empty).

### Open items from STATE, now resolved

- **Real-browser login through the Next `/api` rewrite to the live backend:** verified (Playwright, Chromium, `next start` production build plus uvicorn).
- **`__Host-` cookie on http://localhost:** not applicable. The implementation uses `aiscp_session` (D-15), not a `__Host-` name. Playwright confirms that the browser stores the cookie over plain http://localhost with `httpOnly: true` and `sameSite: "Lax"`, and that it survives a reload.
- **SET-05 DOM canary:** passes. Random `ghp_` and `sk-ant-api03-` canaries are absent from `page.content()` after reload (settings and dashboard), from localStorage and sessionStorage, and from every response body the page received. The test asserts that at least one `/api/` body was captured and that no non-redirect `/api/` body was unreadable. SET-05 is marked complete in REQUIREMENTS.md.

## Deviations from Plan

### Auto-fixed issues

1. **[Rule 3 - Blocking] Added `aiscp.devtools.with_e2e_db` (+13 unit tests)**
   - Found during: Task 2 (e2e script)
   - Issue: the e2e URL contains DB credentials. Deriving and exporting it in bash and PowerShell would mean parsing the env file in shell and putting the URL into script variables.
   - Fix: a small runner, modelled on `with_db_lock`, resolves the URL (explicit or derived), refuses non-`_e2e` names (T-01-50), never prints it, and injects it into the child's env only. A leading `python` is pinned to `sys.executable`, because Windows `CreateProcess` otherwise resolves bare `python` to the base interpreter ("No module named alembic").
   - Files: `platform/backend/src/aiscp/devtools/with_e2e_db.py`, `platform/backend/tests/unit/test_with_e2e_db.py`. Commit `fba21d4`.
2. **[Rule 1 - Bug] E2E admin email `.local` rejected**
   - `create-admin` exited 2 with "Email address is not valid." because `.local` is a special-use domain. Switched to `e2e-admin@aiscp.example`.
3. **[Rule 3 - Blocking] Pre-existing `db-up.ps1` quoting bug**
   - Windows PowerShell 5.1 strips embedded double quotes from native-command arguments, so the psql existence check failed ("syntax error at end of input"), which broke `e2e.ps1`. The SQL is now sent on stdin and the `sh -c` command has no embedded double quotes. Verified: `db-up.ps1` exits 0 and correctly reports existing databases. Commit `fba21d4`.
4. **[Rule 2 - Hardening] `create-admin` subparser `allow_abbrev=False`**
   - Without it, argparse prefix matching would map `--password` onto `--password-stdin`. A test covers this.
5. **[Rule 3] `platform/frontend/.gitignore`** now ignores `test-results/`, `playwright-report/`, `blob-report/` and `playwright/.cache/` (not in the plan's file list).
6. **Spec adjustments beyond the plan text:** the AI key has no "Replace key" button (its submit button is "Save AI settings"), so the spec asserts the configured placeholder "Leave blank to keep the current key" instead. The lockout check asserts HTTP statuses (5 x 401, then 429 even with the correct password) as well as the UI copy. The spec also scans web storage.

### Package installs

- `@playwright/test@~1.65.2` (resolved 1.65.2) and the Playwright Chromium headless shell (`npx playwright install chromium`, chromium-headless-shell v1255). Both are on the operator-approved list from the 01-08 Task 1 checkpoint. `npm install` reported 0 vulnerabilities. Nothing else was installed.

## Task 3: Operator walkthrough (awaiting operator verification)

The stack is **not running**. All servers started by the e2e runs were stopped, and ports 3000 and 8000 are free. Operator steps:

1. Git Bash, repo root: `bash platform/scripts/db-up.sh`. Then terminal 1: `bash platform/scripts/run-backend.sh`. Terminal 2: `bash platform/scripts/run-frontend.sh`. If the dev DB has no admin yet: `source platform/scripts/dev-env.sh && cd platform/backend && uv run aiscp create-admin --email you@example.com`.
2. Open http://localhost:3000. You should be redirected to /login. Log in. Expect a sidebar with Dashboard, Repositories, Findings, Pipelines and Settings, with the Configuration card first on the dashboard.
3. Refresh. You should still be logged in.
4. Settings: save a dummy GitHub token. The button changes to "Replace token" and the input is empty. Reload, then search DevTools Elements for the token: it should not be found.
5. Set the AI provider to OpenAI-compatible with base URL `http://localhost:11434/v1` and a model, and set scanning preferences. The dashboard should show Configured / Customized.
6. Check light and dark themes for contrast. There should be no gradients or decorative animation.
7. Log out. You should be back on /login, and visiting /settings should redirect to /login.

Operator response: _pending_.

## Known Stubs

None introduced by this plan. The Repositories, Findings and Pipelines pages are intentional placeholders (D-31), planned for later phases.

## Threat Flags

None. No new network endpoints or auth paths were added. `with_e2e_db` and `--password-stdin` are local dev tooling covered by T-01-49 and T-01-50.

## Self-Check: PASSED

- All created files exist (checked with `test -f`).
- Commits `8f28cc7`, `72d71c3`, `fba21d4` and `0fa540c` are present in `git log`.
