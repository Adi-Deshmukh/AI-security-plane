---
phase: 01-application-foundation
reviewed: 2026-12-08T00:00:00Z
depth: standard
scope_note: "Committed versions at HEAD d0f56cc (read via git show). Uncommitted Phase 2 working-tree changes were deliberately excluded."
files_reviewed: 48
files_reviewed_list:
  - platform/backend/.python-version
  - platform/backend/alembic.ini
  - platform/backend/migrations/env.py
  - platform/backend/migrations/script.py.mako
  - platform/backend/migrations/versions/0001_foundation.py
  - platform/backend/pyproject.toml
  - platform/backend/src/aiscp/__init__.py
  - platform/backend/src/aiscp/audit/__init__.py
  - platform/backend/src/aiscp/audit/models.py
  - platform/backend/src/aiscp/audit/repository.py
  - platform/backend/src/aiscp/audit/service.py
  - platform/backend/src/aiscp/cli.py
  - platform/backend/src/aiscp/core/__init__.py
  - platform/backend/src/aiscp/core/base.py
  - platform/backend/src/aiscp/core/config.py
  - platform/backend/src/aiscp/core/crypto.py
  - platform/backend/src/aiscp/core/db.py
  - platform/backend/src/aiscp/core/errors.py
  - platform/backend/src/aiscp/core/logging.py
  - platform/backend/src/aiscp/core/middleware.py
  - platform/backend/src/aiscp/core/origin.py
  - platform/backend/src/aiscp/core/redaction.py
  - platform/backend/src/aiscp/core/routing.py
  - platform/backend/src/aiscp/core/scope.py
  - platform/backend/src/aiscp/core/security_headers.py
  - platform/backend/src/aiscp/devtools/__init__.py
  - platform/backend/src/aiscp/devtools/with_db_lock.py
  - platform/backend/src/aiscp/devtools/with_e2e_db.py
  - platform/backend/src/aiscp/health/__init__.py
  - platform/backend/src/aiscp/health/router.py
  - platform/backend/src/aiscp/health/service.py
  - platform/backend/src/aiscp/identity/__init__.py
  - platform/backend/src/aiscp/identity/dependencies.py
  - platform/backend/src/aiscp/identity/models.py
  - platform/backend/src/aiscp/identity/passwords.py
  - platform/backend/src/aiscp/identity/repository.py
  - platform/backend/src/aiscp/identity/router.py
  - platform/backend/src/aiscp/identity/schemas.py
  - platform/backend/src/aiscp/identity/service.py
  - platform/backend/src/aiscp/identity/tokens.py
  - platform/backend/src/aiscp/main.py
  - platform/backend/src/aiscp/models.py
  - platform/backend/src/aiscp/settings/__init__.py
  - platform/backend/src/aiscp/settings/models.py
  - platform/backend/src/aiscp/settings/repository.py
  - platform/backend/src/aiscp/settings/router.py
  - platform/backend/src/aiscp/settings/schemas.py
  - platform/backend/src/aiscp/settings/service.py
findings:
  critical: 1
  warning: 9
  info: 9
  total: 19
status: issues_found
---

# Phase 1: Code Review Report (backend)

**Reviewed:** 2026-12-08
**Depth:** standard
**Files Reviewed:** 48 (committed versions at HEAD `d0f56cc`)
**Status:** issues_found

## Narrative Findings (AI reviewer)

## Summary

The Phase 1 backend is careful in most of the places that are easy to get wrong. The AES-GCM key
ring, AAD binding and fixed-message `UndecryptableError`, the deny-by-default router factories, the
Origin check plus derived CSRF token, the redacting log pipeline, `hide_parameters=True`, and the
masking of secret inputs in 422 bodies are all sound. Every settings query is scoped by
`organization_id`.

The most serious problem is transactional. `get_db` is a `yield` dependency with FastAPI's default
`"request"` scope, so the request transaction commits only **after the response has already been
sent**. Every 2xx write is acknowledged before it is durable, and a client's next request can race
the commit.

Several security claims in ADR 0003 also do not match the code:
- Login does not rotate or revoke a pre-existing session.
- The lockout path does reveal whether an account exists.

Finally, the "write-only secret" guarantee for the AI key can be bypassed by re-pointing
`base_url`. This becomes exploitable as soon as Phase 2 adds the outbound AI client.

## Critical Issues

### CR-01: Request transaction commits after the response is sent (acknowledged writes may be lost; read-after-write race)

**File:** `platform/backend/src/aiscp/core/db.py:86-89` (used via `Depends(get_db)` at `identity/router.py:29`, `settings/router.py:41`, `identity/dependencies.py:34`)
**Issue:** `get_db` yields inside `session_scope()`, which calls `session.commit()` after the
`yield`. In FastAPI 0.165.2 (verified in the installed `fastapi/routing.py`, lines 157-163), a
yield dependency with the default `scope="request"` is closed by `request_stack` only **after**
`await response(scope, receive, send)`. As a result:
- `PUT /settings/credentials/{kind}`, `PUT /settings/scanning`, `PUT /settings/ai-provider`
  (success path), `POST /auth/logout`, the session-touch writes and `POST /auth/login` (success)
  all return 2xx before `COMMIT` runs. If the commit then fails (connection drop, serialization
  failure, server shutdown, `statement_timeout`), the client has already been told the credential
  is configured or the session exists, but nothing was persisted. The exception surfaces only as an
  "unhandled_error" log after the response has started (`middleware.py:69-72` re-raises).
- A client that sends its next request as soon as it gets the response can be served before the
  commit lands. Two examples: login 200 followed at once by `GET /auth/me` (the session row is not
  yet visible, so the client gets a spurious 401), and `PUT` followed by a stale `GET`. Under the
  threadpool this race is real. The sequential `TestClient` suites cannot observe it.
- The user-row `FOR UPDATE` lock taken by `authenticate` is held until after the response is
  written.

**Fix:** Commit before the response is produced. Either scope the session dependency to the
function, or commit explicitly in the handler/service boundary:
```python
# identity/router.py, settings/router.py, identity/dependencies.py
DbSession = Annotated[Session, Depends(get_db, scope="function")]
```
(Every `Depends(get_db)` must use the same scope so the per-request cache yields one session.)
Add a regression test that monkeypatches `Session.commit` to raise and asserts that the client
receives a 500, not a 2xx.

## Warnings

### WR-01: Login does not invalidate a pre-existing session (ADR 0003 claims "rotation on login: Implemented")

**File:** `platform/backend/src/aiscp/identity/router.py:41-59`, `identity/service.py:220-243`
**Issue:** `login` never reads the incoming `aiscp_session` cookie. It only creates a new row, so
any session the browser (or an attacker who planted or stole the cookie) already held stays valid
until it expires naturally: 12 h idle, up to 7 days absolute. CLAUDE.md requires "Rotate the
session token on login, invalidating any pre-existing session cookie", and the ADR marks this as
implemented.
**Fix:** In `login`, before `create_session`, call
`service.logout(request.cookies.get(settings.session_cookie_name, ""))`, or delete it by hash.
Add a test asserting that the old cookie returns 401 after a re-login.

### WR-02: Account enumeration through lockout status and timing (contradicts ADR "no account enumeration")

**File:** `platform/backend/src/aiscp/identity/service.py:140-159`, `identity/router.py:63-65`
**Issue:**
- An unknown email always gets 401 after a dummy argon2 verify. A known email gets 429 with
  `Retry-After` after `lockout_threshold` bad attempts, so five guesses reveal whether an address
  is the admin account.
- The locked path also skips argon2 entirely (line 155), so it answers measurably faster than the
  unknown-account path. That is a second, timing-based oracle.

**Fix:** Either track failures for unknown emails too (a synthetic counter keyed by
`hash(lower(email))`) so they also produce 429, or return the same 401 for locked accounts and
surface the lock only in the audit log. In either case, run `dummy_verify()` on the locked path to
equalise timing. Update ADR 0003 to match whatever is chosen.

### WR-03: Stored AI API key is not bound to its destination; `base_url` can be re-pointed to exfiltrate it

**File:** `platform/backend/src/aiscp/settings/service.py:239-254`, `settings/schemas.py:65-86`
**Issue:** `PUT /settings/ai-provider` can change `provider` and `base_url` without re-supplying
`api_key`, and the stored key is kept. `validate_base_url` accepts any `https` host, including
private, link-local and metadata ranges (for example `https://169.254.169.254`). Once the Phase 2
AI client sends the decrypted key to `base_url`, anyone with a hijacked session can switch the
provider to `openai_compatible` with an attacker host and receive the key, without ever knowing it.
That defeats the write-only secret design. It also gives an SSRF primitive from the backend.
**Fix:** When `provider` or `base_url` changes, clear the stored `ai_api_key` (or require
`api_key` in the same request), and audit that. Resolve the host and reject private, loopback
(outside dev), link-local and metadata addresses when the Phase 2 client connects (and on
redirects). Treat this as a blocker for the Phase 2 outbound client.

### WR-04: `base_url` accepts query strings, so a key-in-URL is stored and returned in plaintext

**File:** `platform/backend/src/aiscp/settings/schemas.py:65-86`, `settings/schemas.py:180-186`
**Issue:** `validate_base_url` rejects userinfo and fragments but allows `?query`. Gemini-style
`https://...?key=AIza...` URLs are common. Such a URL would be stored unencrypted in
`ai_provider_configs.base_url` and echoed back by `GET /settings` (`AIProviderConfigOut.base_url`).
This violates "stored keys/tokens never returned by any API response".
**Fix:** Reject `parts.query` (and a trailing `?`), as `_check_origins` already does in config,
and run `redact_text` over the value as a second safety net, rejecting it if anything changes.

### WR-05: Audit metadata values are never screened; user free text goes into the immutable audit log

**File:** `platform/backend/src/aiscp/settings/service.py:256-267`, `audit/service.py:81-84`
**Issue:** `AuditService.record` checks metadata *keys* only. `ai_config.updated` stores the
user-supplied `model` string (free text, up to 200 characters, no character-set restriction).
A key pasted into the wrong field therefore becomes permanent: the trigger blocks UPDATE, DELETE
and TRUNCATE, so it can never be purged. The log redaction pipeline does not apply to DB rows.
**Fix:** Restrict `model` to a model-id charset (for example `^[A-Za-z0-9._:/@-]{1,200}$`). In
`record`, walk the metadata values and reject any string where `redact_text(v) != v`.

### WR-06: `get_db` ignores `app.state.settings` (settings split-brain)

**File:** `platform/backend/src/aiscp/core/db.py:86-89` vs `identity/dependencies.py:26-29`, `health/router.py:16-19`
**Issue:** `app_settings` and `health_engine` use the `Settings` passed to `create_app(settings)`,
but `get_db` calls `session_scope()`, which falls back to the global `get_settings()` read from the
environment. An app built with explicit settings will therefore:
- authenticate against one database while `/health/ready` probes another, or
- crash with `ConfigError` when the environment is not configured.

Only the test override hides this.
**Fix:** `def get_db(request: Request) -> Iterator[Session]: with session_scope(request.app.state.settings) as s: yield s`.

### WR-07: Unvalidated security-relevant settings and unsafe defaults

**File:** `platform/backend/src/aiscp/core/config.py:89-107`
**Issue:**
- `lockout_threshold`, `lockout_window_minutes`, `lockout_duration_minutes`,
  `session_idle_minutes` and `session_absolute_days` have no bounds. A value of `0` or a negative
  number either locks the account on every failure or makes every session expire instantly (or
  never lock). This goes against the "fail fast" configuration principle.
- `env` defaults to `"development"`. A deployment that forgets `AISCP_ENV` therefore exposes
  `/docs` and `/openapi.json` and skips the `cookie_secure` enforcement.
- `extra="ignore"` (QUICKREF and the stack notes say `extra=forbid`) silently drops mistyped
  `AISCP_*` variables, for example `AISCP_LOCKOUT_THRESHOLDS`.
- `log_level` is validated only later, in `configure_logging`, not by `check-config`.

**Fix:** Use `Annotated[int, Field(ge=1, le=...)]` for the numeric fields, a `Literal` for
`log_level`, and require `env` explicitly (no default), or default it to `"production"`. Either
reject unknown `AISCP_`-prefixed variables or document why `ignore` was chosen.

### WR-08: Client-supplied `X-Request-ID` is persisted into the append-only audit log

**File:** `platform/backend/src/aiscp/core/middleware.py:26-30`, `audit/service.py:86-88`, `settings/router.py:44-48`
**Issue:** Any `X-Request-ID` matching `[A-Za-z0-9-]{8,64}` is adopted verbatim. It is then
written as `audit_events.request_id` for logins, credential changes and so on. An attacker can
reuse another request's ID, or choose misleading ones, which corrupts the correlation between
immutable audit rows and logs.
**Fix:** Always generate the server request ID. If an incoming ID is useful, log it in a separate
`client_request_id` field and never write it to audit rows.

### WR-09: Readiness depends on the source-tree `alembic.ini`; non-editable installs are permanently not ready

**File:** `platform/backend/src/aiscp/health/service.py:22, 45-47`
**Issue:** `ALEMBIC_INI = parents[3] / "alembic.ini"` exists only in an editable checkout. The
wheel (`packages = ["src/aiscp"]`) ships neither `alembic.ini` nor `migrations/`. In a container
or wheel install, `ScriptDirectory.from_config` raises `CommandError`, and `/health/ready` returns
503 `migrations: "error"` forever.
**Fix:** Package the migrations inside `aiscp` (for example `aiscp/migrations`) and build the
`Config` programmatically with `script_location` set via `importlib.resources`.

## Info

### IN-01: Lockout is a targeted DoS with no recovery tool
**File:** `platform/backend/src/aiscp/identity/service.py:182-204`, `cli.py:138-142`. This is
accepted in ADR 0003, but there is no `aiscp unlock-user` command, so the only recovery is waiting
or running manual SQL. Add the unlock CLI before any network exposure.

### IN-02: Expired sessions are only deleted when presented
**File:** `platform/backend/src/aiscp/identity/service.py:257-259`. Abandoned sessions stay
forever: there is no sweeper and no per-user cap. Add a periodic purge
(`DELETE ... WHERE absolute_expires_at < now() OR idle_expires_at < now()`).

### IN-03: Session scope is not re-validated against membership
**File:** `platform/backend/src/aiscp/identity/service.py:263-268`. `organization_id` is frozen
into the session row, so removing a membership does not revoke live sessions. This is harmless
for the single-user MVP, but it is a tenant-isolation gap for multi-tenancy. Join `memberships` in
`get_by_hash`.

### IN-04: Audit immutability relies on a trigger the application role can disable
**File:** `platform/backend/migrations/versions/0001_foundation.py:243-268`. The app connects as
the table owner, which can run `ALTER TABLE ... DISABLE TRIGGER` or `DROP`. Use a separate
non-owner runtime role with INSERT/SELECT-only grants on `audit_events`.

### IN-05: TrustedHost cannot match bracketed IPv6 hosts
**File:** `platform/backend/src/aiscp/core/middleware.py:88-92`. `[::1]:8000` normalises to
`[::1]`, which never equals the allow-list entry `::1`. Strip the brackets before comparing.

### IN-06: Session cookie lacks the `__Host-` prefix
**File:** `platform/backend/src/aiscp/core/config.py:97`, `identity/router.py:50-58`. When
`cookie_secure` is true, use `__Host-aiscp_session` to prevent subdomain cookie injection.

### IN-07: `create-admin` prints raw tracebacks for DB errors
**File:** `platform/backend/src/aiscp/cli.py:74-90`. `SQLAlchemyError` and `OperationalError` are
not caught. The traceback bypasses the redaction pipeline, because the CLI never configures
logging. Catch `SQLAlchemyError` and print a fixed message.

### IN-08: `reveal_for_internal_use` is not audited; AAD lacks a version/domain prefix
**File:** `platform/backend/src/aiscp/settings/service.py:194-205`, `core/crypto.py:51-53`.
Decryption for outbound use leaves no audit trail. The AAD format `org|kind|row` has no
`aiscp:v1:` prefix (the prefix the stack notes recommend), so any future format change needs a
re-encryption migration.

### IN-09: Undeclared runtime dependency `python-dotenv`
**File:** `platform/backend/src/aiscp/devtools/with_db_lock.py:23`, `devtools/with_e2e_db.py:27`.
These modules import `dotenv`, which is only present as a transitive dependency of
pydantic-settings. Declare it in the dev dependency group.

---

_Reviewed: 2026-12-08_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
