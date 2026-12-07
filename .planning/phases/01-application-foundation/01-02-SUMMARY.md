---
phase: 01-application-foundation
plan: 02
subsystem: http-core
tags: [structlog, redaction, problem-json, rfc9457, middleware, fastapi, request-id]
requires: [01-01]
provides:
  - "aiscp.core.redaction: redact_event, redact_text, REDACTED, MAX_DEPTH"
  - "aiscp.core.logging: configure_logging(settings), get_logger(name), reset_logging(), FOREIGN_LOGGERS"
  - "aiscp.core.errors: AppError + BadRequest/Unauthorized/Forbidden/NotFound/Conflict/TooManyRequests, problem_response, internal_error_response, request_id_for, install_exception_handlers, PROBLEM_MEDIA_TYPE"
  - "aiscp.core.middleware: RequestContextMiddleware (outermost), TrustedHostProblemMiddleware"
  - "aiscp.main.create_app(settings=None) with '# --- inner middleware' and '# --- routers ---' blocks"
affects: [01-03, 01-04, 01-05, 01-06, 01-07, 01-08, 01-09, 01-10]
tech-stack:
  added: []
  patterns: [pure ASGI middleware, problem+json everywhere, redaction-before-render, emit-time stderr resolution, app factory without import-time app]
key-files:
  created:
    - platform/backend/src/aiscp/core/redaction.py
    - platform/backend/src/aiscp/core/logging.py
    - platform/backend/src/aiscp/core/errors.py
    - platform/backend/src/aiscp/core/middleware.py
    - platform/backend/src/aiscp/main.py
    - platform/backend/tests/unit/test_redaction.py
    - platform/backend/tests/unit/test_logging.py
    - platform/backend/tests/unit/test_errors.py
    - platform/backend/tests/unit/test_app_factory.py
  modified:
    - platform/backend/tests/conftest.py
decisions:
  - "Unhandled exceptions are caught inside RequestContextMiddleware (outermost app middleware), logged once as unhandled_error and answered with the generic 500 problem, so 500s carry X-Request-ID and request_id is in the log line. The Exception handler from install_exception_handlers stays registered as a fallback (it runs in Starlette's ServerErrorMiddleware, outside user middleware)."
  - "Host check is an own pure-ASGI TrustedHostProblemMiddleware (exact, '*' and '*.domain' patterns, port stripped, IPv6-aware) rather than a Starlette subclass."
  - "configure_logging removes every root handler so exactly one handler renders; the handler resolves sys.stderr at emit time."
  - "Redaction key rule is a case-insensitive substring match (token_count is masked by design); value patterns extended to gh[pousr]_ (incl. ghs_ installation tokens) and URL userinfo passwords."
metrics:
  duration: "~45 min"
  completed: 2026-12-08
  tasks: 2
  files: 10
---

# Phase 1 Plan 02: Logging, redaction, problem+json errors and app factory Summary

Every log line goes through one structlog pipeline, whether it comes from structlog or from stdlib loggers (uvicorn, SQLAlchemy, Alembic). The pipeline is merge_contextvars → level → logger → UTC ISO timestamp → format_exc_info → redact_event → JSON renderer. Redaction runs after exception formatting, so tracebacks are masked too. Every error response is an RFC 9457 `application/problem+json` document carrying `request_id`; validation errors return only `loc` and `msg`. A pure-ASGI request-context middleware stamps `X-Request-ID` on every response, including host rejections and 500s. `create_app()` is the factory that later plans mount routers into.

## Tasks

| Task | Name | Commit |
|------|------|--------|
| 1 (RED) | Failing redaction/logging tests | 33f5606 |
| 1 (GREEN) | Redaction processor + structlog pipeline | b4a1e9d |
| 2 (RED) | Failing errors/app-factory tests | 3199ecc |
| 2 (GREEN) | Problem+json, middleware, create_app (+ logging hardening) | e20d8bc |

## Verification (actual results)

- RED runs: both test pairs failed at collection with `ModuleNotFoundError`, as expected, before any implementation existed.
- Task 1 GREEN: `pytest tests/unit/test_redaction.py tests/unit/test_logging.py` gave 53 passed.
- Final `bash platform/scripts/backend-gates.sh` exited 0:
  - ruff check reported "All checks passed!".
  - ruff format reported "17 files already formatted".
  - mypy strict reported "no issues found in 17 source files".
  - pytest gave **123 passed**.
- One warning remains: Starlette's `StarletteDeprecationWarning` about using httpx with the TestClient. It comes from a third-party package and is out of scope.
- I did not run a live `uvicorn --factory` smoke test, because a tool hook blocked the command. The factory, middleware and handlers are exercised end to end through Starlette's TestClient.

## Deviations from Plan

1. **[Rule 1 - Bug] The log handler held a stale stream.** `StreamHandler(sys.stderr)` keeps the object that was stderr at configure time. In tests that object was later closed. The stdlib `handleError` then printed the raw, **unredacted** record (message and args) to stderr. Fix: `_AiscpHandler` resolves `sys.stderr` at emit time. Its `handleError` writes only a fixed notice: the error type plus the logger name. Test `test_write_failure_never_dumps_the_raw_record`. Commit e20d8bc.
2. **[Rule 2 - Security] httpx and httpcore log full URLs, query strings included, at INFO.** Both are capped at WARNING. Test `test_http_client_loggers_do_not_log_urls_at_info`. Commit e20d8bc.
3. **[Rule 2 - Security] Wider value patterns than the plan listed.**
   - The plan's `ghp_` became `gh[pousr]_`, which also covers `ghs_` GitHub App installation tokens.
   - Passwords in URL userinfo (DB URLs in driver errors) are masked.
   - Lookbehind guards prevent false positives such as `task-…` matching `sk-…`.
   - Bearer tokens must be at least 8 characters, so prose like "bearer of" is not masked.
   - The key rule adds `credential` and the `api-key`/`private-key` hyphen forms.
4. **[Rule 2] An invalid `AISCP_LOG_LEVEL` raises `ConfigError` naming the setting.** Previously it was a raw ValueError that echoed the value. Test added. Commit b4a1e9d.
5. **[Rule 2] A non-negative check was added to `TooManyRequestsError(retry_after_seconds)`.** The parameter is optional, which keeps the plan's "accepts" contract.
6. **Test wiring fixes after the RED commit** (folded into e20d8bc; no assertion was weakened):
   - Two tests requested `capsys` after the app fixture. That ordering issue disappeared once the emit-time handler fix went in.
   - The non-ASCII `X-Request-ID` case is now sent as raw bytes, because httpx rejects non-ASCII str headers.
7. **Addition: an autouse `_reset_logging` fixture in `tests/conftest.py`.** It calls `aiscp.core.logging.reset_logging()` if the module is loaded, so the configured logging does not leak between tests.
8. **Contract note:** the plan frontmatter mentions a "module-level app for uvicorn --factory", but the action text says there must be no import-time app. I followed the action text: `uvicorn aiscp.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log`. Test `test_importing_main_does_not_build_an_app` enforces this.

## Known Stubs

None. The `# --- routers ---` block is intentionally empty; later plans add routers there.

## Threat Flags

None beyond the plan's register. T-01-05 through T-01-10 are mitigated and covered by tests. The handleError leak path (deviation 1) and the httpx URL logging (deviation 2) were found and closed under T-01-06.

## Self-Check: PASSED

All created and modified files exist. Commits 33f5606, b4a1e9d, 3199ecc and e20d8bc are on `feat/mvp-foundation`.
