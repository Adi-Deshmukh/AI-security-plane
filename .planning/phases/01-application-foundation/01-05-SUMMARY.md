---
phase: 01-application-foundation
plan: 05
subsystem: api
tags: [fastapi, auth, sessions, csrf, origin, security-headers, health, openapi, tdd]
requires: [01-02, 01-03, 01-04]
provides:
  - "aiscp.core.routing: public_router(**kw), protected_router(**kw) (session + CSRF dependencies on every route)"
  - "aiscp.identity.dependencies: require_session, require_csrf, current_session, get_scope, app_settings; CurrentSession, CurrentScope, AppSettings aliases"
  - "aiscp.core.origin.OriginCheckMiddleware; aiscp.core.security_headers.SecurityHeadersMiddleware"
  - "GET /api/v1/health/live, /api/v1/health/ready (200/503 HealthReady)"
  - "POST /api/v1/auth/login (public), POST /auth/logout (204), GET /auth/me (AuthState), GET /auth/csrf"
  - "aiscp export-openapi --out PATH"
  - "tests/api harness: make_settings, api_settings, app, client, admin, logged_in_client, override_db, make_client, login"
affects: [01-07, 01-08, 01-09]
tech-stack:
  added: []
  patterns:
    - "deny-by-default routing via router factories plus a route-enumeration test with an explicit PUBLIC set"
    - "pure ASGI middleware for origin checks and security headers (no response buffering)"
    - "routes commit explicitly before raising when bookkeeping must survive the error"
    - "settings read from app.state.settings in dependencies (never re-read from the environment)"
key-files:
  created:
    - platform/backend/src/aiscp/core/routing.py
    - platform/backend/src/aiscp/core/origin.py
    - platform/backend/src/aiscp/core/security_headers.py
    - platform/backend/src/aiscp/health/__init__.py
    - platform/backend/src/aiscp/health/service.py
    - platform/backend/src/aiscp/health/router.py
    - platform/backend/src/aiscp/identity/dependencies.py
    - platform/backend/src/aiscp/identity/schemas.py
    - platform/backend/src/aiscp/identity/router.py
    - platform/backend/tests/api/__init__.py
    - platform/backend/tests/api/conftest.py
    - platform/backend/tests/api/test_health.py
    - platform/backend/tests/api/test_csrf_origin.py
    - platform/backend/tests/api/test_security_headers.py
    - platform/backend/tests/api/test_route_security.py
    - platform/backend/tests/api/test_auth_api.py
  modified:
    - platform/backend/src/aiscp/main.py
    - platform/backend/src/aiscp/cli.py
    - platform/backend/src/aiscp/core/db.py
    - .planning/QUICKREF.md
decisions:
  - "The route-enumeration test walks FastAPI's included-router tree with fastapi.routing.iter_route_contexts (FastAPI >= 0.137 keeps _IncludedRouter nodes in app.routes)"
  - "The no-store prefix match is segment-aware: /api/v1/auth and /api/v1/auth/... match, /api/v1/authority does not"
  - "An Origin header that is present (including 'null') is authoritative; Referer is used only when Origin is absent or empty; a Referer with userinfo is rejected"
  - "Multiple concurrent sessions per user are allowed; login does not revoke earlier sessions (per plan behaviour)"
  - "require_session commits before raising 401 so deletion of an expired session persists"
  - "create_db_engine sets connect_timeout=5s so readiness and requests cannot hang on an unreachable DB host"
  - "The API test get_db override mirrors production commit/rollback semantics, so the commit-before-raise behaviour is actually proven (mutation-checked)"
metrics:
  duration: ~17min
  completed: 2026-12-08
  tasks: 3
  files: 20
---

# Phase 1 Plan 05: Auth/health HTTP surface with deny-by-default routing Summary

Login/logout/me/csrf and health live/ready routes on FastAPI, with session + CSRF dependencies applied by a `protected_router` factory, an Origin/Referer allow-list middleware for every unsafe `/api/` request (login included), nosniff/no-store security headers, a route-enumeration test that proves every non-public `/api` route answers 401 without a session, and an offline `aiscp export-openapi` command.

## What was built

- **Health** (`health/service.py`, `health/router.py`): `live` returns `{status: "ok"}` and touches nothing else. `ready` runs `SELECT 1` under `SET LOCAL statement_timeout = 2000`, then compares `MigrationContext.get_current_heads()` with the script heads from `<backend>/alembic.ini`. That path is resolved as `Path(__file__).parents[3]`, which works because the backend is an editable install. It returns 200 or 503 with the fixed vocabulary only. Failures are logged with the exception class name only.
- **Routing** (`core/routing.py`): `public_router` and `protected_router`. The protected factory imports `require_session` and `require_csrf` lazily, so `aiscp.core` does not import the identity domain at load time.
- **Dependencies** (`identity/dependencies.py`): `require_session` reads the `settings.session_cookie_name` cookie, resolves it through `AuthService.resolve_session` and stores the result on `request.state.auth`. `require_csrf` is a no-op for GET/HEAD/OPTIONS; otherwise it checks `X-CSRF-Token` with `csrf_matches` and returns 403 `"CSRF token missing or invalid."` on failure. `get_scope` returns the session's `Scope`.
- **Middleware** (`create_app` order, outer to inner): RequestContext → SecurityHeaders → OriginCheck → TrustedHost → app. Origin rejections therefore carry X-Request-ID, nosniff and (on auth/settings paths) no-store.
- **Auth routes** (`identity/router.py`, `identity/schemas.py`):
  - Login returns `AuthState{email, csrf_token}` and sets `aiscp_session` with HttpOnly, SameSite=Lax, Path=/, Max-Age equal to the absolute lifetime, and Secure when `cookie_secure` is set.
  - `LoginFailed` → `db.commit()` then 401 `"Invalid email or password."`. `LoginLocked` → `db.commit()` then 429 with Retry-After.
  - Logout deletes the session and clears the cookie using the same attributes.
  - `LoginRequest` uses `extra="forbid"` and accepts the password as a `SecretStr` of 1..1024 characters.
- **CLI**: `aiscp export-openapi --out PATH` builds the app from the current settings, writes `json.dumps(indent=2, sort_keys=True) + "\n"` with LF line endings, creates parent directories, and returns exit 2 on a config error. It never connects to the DB.

## Verification (actual results)

- `bash platform/scripts/backend-gates.sh` exited 0 (ruff check, ruff format --check, mypy --strict on 68 files, alembic upgrade and check, **421 passed**; it was 339 before this plan).
- `pytest tests/api` passed all 82 tests.
- Mutation check: removing `db.commit()` from the `LoginFailed` branch made `test_failed_login_is_committed_before_the_401` and `test_unknown_account_failure_is_audited` fail. The commit was then restored.
- `uv run aiscp export-openapi --out <scratch>/openapi.json` wrote all six paths: auth csrf/login/logout/me and health live/ready.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Route enumeration had to walk FastAPI's router tree**
- **Found during:** Task 2
- **Issue:** In FastAPI 0.165, `app.routes` contains `_IncludedRouter` nodes, which have no `.path`, so a flat `app.routes` scan sees no `/api` routes.
- **Fix:** The test uses the public `fastapi.routing.iter_route_contexts(app.routes)` to get effective prefixed paths. It also asserts that every `/api` route is an `APIRoute`.
- **Commit:** f6b2747

**2. [Rule 2 - Missing critical] Engine connect timeout**
- **Found during:** Task 1
- **Issue:** libpq has no connect timeout by default, so `/health/ready` (or any request) could hang indefinitely on a blackholed DB host.
- **Fix:** `create_db_engine` now passes `connect_args={"connect_timeout": 5}`.
- **Files modified:** platform/backend/src/aiscp/core/db.py
- **Commit:** 49528ce

**3. [Rule 1 - Test correctness] The get_db override mirrors production semantics**
- **Found during:** Task 3
- **Issue:** A plain `yield session` override never rolls back on errors, so the failed-login persistence test would have passed even without the route's commit.
- **Fix:** `override_db` now commits on success and rolls back when the handler raises, just like `get_db`. The mutation check above confirms the test catches a missing commit.
- **Commit:** acd4f82

**4. [Sequencing] `protected_router` landed in Task 2 and the health router was mounted in Task 1**
- `protected_router` was added in Task 2 together with `identity/dependencies.py`, so every commit passes mypy. The health router was mounted in `main.py` in Task 1 because the health tests need it. Neither change affects the final behaviour.

## Known Stubs

None.

## Threat Flags

None. All new surface (health, login, logout/me/csrf, the export-openapi CLI) is covered by T-01-30..T-01-38, and each mitigation is tested.

## Notes for later plans

- New routers must come from `public_router` or `protected_router` and be mounted in `create_app` under `API_PREFIX`. Any public addition must be added to `PUBLIC` in `tests/api/test_route_security.py`, and `MIN_PROTECTED_ENDPOINTS` should be raised as protected routes land.
- `get_db` in production still uses `get_settings()` (the global settings) rather than `app.state.settings`. This is harmless today because both resolve to the same env, but it is worth unifying when workers or multiple apps arrive.
- `/api/v1/settings*` responses already get `Cache-Control: no-store` (path-based), ready for plan 07.

## Self-Check: PASSED
