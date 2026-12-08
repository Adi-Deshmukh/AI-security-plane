---
phase: 01-application-foundation
reviewed: 2026-12-08
depth: standard
scope: committed HEAD d0f56cc (uncommitted Phase 2 work excluded)
files_reviewed: 120
findings:
  critical: 2
  warning: 18
  info: 16
  total: 36
status: issues_found
sources: [01-REVIEW-backend.md, 01-REVIEW-frontend.md]
---

# Phase 1 Code Review (merged)

Two parallel reviewers covered the phase: backend (prefix `BE-`) and frontend + scripts (prefix `FE-`).
Orchestrator spot-checks: BE-CR-01 (get_db commits after the response is sent; confirmed in FastAPI 0.165.2 `routing.py`, request-scoped yield deps exit after `await response(...)`) and FE-CR-01 (login redirect loop with a dead session cookie; confirmed: no 401 path clears `aiscp_session`, and `decideRedirect` sends `/login` to `/` when the cookie exists) are CONFIRMED.

# Backend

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

### BE-CR-01: Request transaction commits after the response is sent (acknowledged writes may be lost; read-after-write race)

**Status:** fixed in 94f470a (tests f22e66e, quick task 261208-n6d)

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

### BE-WR-01: Login does not invalidate a pre-existing session (ADR 0003 claims "rotation on login: Implemented")

**File:** `platform/backend/src/aiscp/identity/router.py:41-59`, `identity/service.py:220-243`
**Issue:** `login` never reads the incoming `aiscp_session` cookie. It only creates a new row, so
any session the browser (or an attacker who planted or stole the cookie) already held stays valid
until it expires naturally: 12 h idle, up to 7 days absolute. CLAUDE.md requires "Rotate the
session token on login, invalidating any pre-existing session cookie", and the ADR marks this as
implemented.
**Fix:** In `login`, before `create_session`, call
`service.logout(request.cookies.get(settings.session_cookie_name, ""))`, or delete it by hash.
Add a test asserting that the old cookie returns 401 after a re-login.

### BE-WR-02: Account enumeration through lockout status and timing (contradicts ADR "no account enumeration")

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

### BE-WR-03: Stored AI API key is not bound to its destination; `base_url` can be re-pointed to exfiltrate it

**Status:** fixed in 86fd6c7 (tests b4ec2e7, quick task 261208-n6d; literal-host checks only, resolve-time SSRF checks remain a TODO for the outbound AI client)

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

### BE-WR-04: `base_url` accepts query strings, so a key-in-URL is stored and returned in plaintext

**Status:** fixed in 86fd6c7 (tests b4ec2e7, quick task 261208-n6d)

**File:** `platform/backend/src/aiscp/settings/schemas.py:65-86`, `settings/schemas.py:180-186`
**Issue:** `validate_base_url` rejects userinfo and fragments but allows `?query`. Gemini-style
`https://...?key=AIza...` URLs are common. Such a URL would be stored unencrypted in
`ai_provider_configs.base_url` and echoed back by `GET /settings` (`AIProviderConfigOut.base_url`).
This violates "stored keys/tokens never returned by any API response".
**Fix:** Reject `parts.query` (and a trailing `?`), as `_check_origins` already does in config,
and run `redact_text` over the value as a second safety net, rejecting it if anything changes.

### BE-WR-05: Audit metadata values are never screened; user free text goes into the immutable audit log

**File:** `platform/backend/src/aiscp/settings/service.py:256-267`, `audit/service.py:81-84`
**Issue:** `AuditService.record` checks metadata *keys* only. `ai_config.updated` stores the
user-supplied `model` string (free text, up to 200 characters, no character-set restriction).
A key pasted into the wrong field therefore becomes permanent: the trigger blocks UPDATE, DELETE
and TRUNCATE, so it can never be purged. The log redaction pipeline does not apply to DB rows.
**Fix:** Restrict `model` to a model-id charset (for example `^[A-Za-z0-9._:/@-]{1,200}$`). In
`record`, walk the metadata values and reject any string where `redact_text(v) != v`.

### BE-WR-06: `get_db` ignores `app.state.settings` (settings split-brain)

**Status:** fixed in 94f470a (tests f22e66e, quick task 261208-n6d)

**File:** `platform/backend/src/aiscp/core/db.py:86-89` vs `identity/dependencies.py:26-29`, `health/router.py:16-19`
**Issue:** `app_settings` and `health_engine` use the `Settings` passed to `create_app(settings)`,
but `get_db` calls `session_scope()`, which falls back to the global `get_settings()` read from the
environment. An app built with explicit settings will therefore:
- authenticate against one database while `/health/ready` probes another, or
- crash with `ConfigError` when the environment is not configured.

Only the test override hides this.
**Fix:** `def get_db(request: Request) -> Iterator[Session]: with session_scope(request.app.state.settings) as s: yield s`.

### BE-WR-07: Unvalidated security-relevant settings and unsafe defaults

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

### BE-WR-08: Client-supplied `X-Request-ID` is persisted into the append-only audit log

**File:** `platform/backend/src/aiscp/core/middleware.py:26-30`, `audit/service.py:86-88`, `settings/router.py:44-48`
**Issue:** Any `X-Request-ID` matching `[A-Za-z0-9-]{8,64}` is adopted verbatim. It is then
written as `audit_events.request_id` for logins, credential changes and so on. An attacker can
reuse another request's ID, or choose misleading ones, which corrupts the correlation between
immutable audit rows and logs.
**Fix:** Always generate the server request ID. If an incoming ID is useful, log it in a separate
`client_request_id` field and never write it to audit rows.

### BE-WR-09: Readiness depends on the source-tree `alembic.ini`; non-editable installs are permanently not ready

**File:** `platform/backend/src/aiscp/health/service.py:22, 45-47`
**Issue:** `ALEMBIC_INI = parents[3] / "alembic.ini"` exists only in an editable checkout. The
wheel (`packages = ["src/aiscp"]`) ships neither `alembic.ini` nor `migrations/`. In a container
or wheel install, `ScriptDirectory.from_config` raises `CommandError`, and `/health/ready` returns
503 `migrations: "error"` forever.
**Fix:** Package the migrations inside `aiscp` (for example `aiscp/migrations`) and build the
`Config` programmatically with `script_location` set via `importlib.resources`.

## Info

### BE-IN-01: Lockout is a targeted DoS with no recovery tool
**File:** `platform/backend/src/aiscp/identity/service.py:182-204`, `cli.py:138-142`. This is
accepted in ADR 0003, but there is no `aiscp unlock-user` command, so the only recovery is waiting
or running manual SQL. Add the unlock CLI before any network exposure.

### BE-IN-02: Expired sessions are only deleted when presented
**File:** `platform/backend/src/aiscp/identity/service.py:257-259`. Abandoned sessions stay
forever: there is no sweeper and no per-user cap. Add a periodic purge
(`DELETE ... WHERE absolute_expires_at < now() OR idle_expires_at < now()`).

### BE-IN-03: Session scope is not re-validated against membership
**File:** `platform/backend/src/aiscp/identity/service.py:263-268`. `organization_id` is frozen
into the session row, so removing a membership does not revoke live sessions. This is harmless
for the single-user MVP, but it is a tenant-isolation gap for multi-tenancy. Join `memberships` in
`get_by_hash`.

### BE-IN-04: Audit immutability relies on a trigger the application role can disable
**File:** `platform/backend/migrations/versions/0001_foundation.py:243-268`. The app connects as
the table owner, which can run `ALTER TABLE ... DISABLE TRIGGER` or `DROP`. Use a separate
non-owner runtime role with INSERT/SELECT-only grants on `audit_events`.

### BE-IN-05: TrustedHost cannot match bracketed IPv6 hosts
**File:** `platform/backend/src/aiscp/core/middleware.py:88-92`. `[::1]:8000` normalises to
`[::1]`, which never equals the allow-list entry `::1`. Strip the brackets before comparing.

### BE-IN-06: Session cookie lacks the `__Host-` prefix
**File:** `platform/backend/src/aiscp/core/config.py:97`, `identity/router.py:50-58`. When
`cookie_secure` is true, use `__Host-aiscp_session` to prevent subdomain cookie injection.

### BE-IN-07: `create-admin` prints raw tracebacks for DB errors
**File:** `platform/backend/src/aiscp/cli.py:74-90`. `SQLAlchemyError` and `OperationalError` are
not caught. The traceback bypasses the redaction pipeline, because the CLI never configures
logging. Catch `SQLAlchemyError` and print a fixed message.

### BE-IN-08: `reveal_for_internal_use` is not audited; AAD lacks a version/domain prefix
**File:** `platform/backend/src/aiscp/settings/service.py:194-205`, `core/crypto.py:51-53`.
Decryption for outbound use leaves no audit trail. The AAD format `org|kind|row` has no
`aiscp:v1:` prefix (the prefix the stack notes recommend), so any future format change needs a
re-encryption migration.

### BE-IN-09: Undeclared runtime dependency `python-dotenv`
**File:** `platform/backend/src/aiscp/devtools/with_db_lock.py:23`, `devtools/with_e2e_db.py:27`.
These modules import `dotenv`, which is only present as a transitive dependency of
pydantic-settings. Declare it in the dev dependency group.

---

_Reviewed: 2026-12-08_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_


# Frontend and scripts

# Phase 1: Code Review Report (frontend + scripts)

**Reviewed:** 2026-12-08T10:50:26Z
**Depth:** standard
**Files Reviewed:** 72 (favicon.ico skipped as binary)
**Status:** issues_found

## Summary

I reviewed the committed (HEAD `d0f56cc`) versions of the Phase 1 frontend, compose file and dev/e2e scripts. I did not look at the uncommitted Phase 2 working-tree changes. I checked the backend only where frontend behaviour depends on it: cookie handling in `identity/router.py` and `identity/dependencies.py`, `cli._read_password_stdin`, and secret stripping in `settings/schemas.py`.

**What holds up:**
- **Secrets:** secret handling in the UI is careful. Inputs are uncontrolled and never pre-filled. They are cleared as the request body is built. The value goes into mutation variables only as a one-shot wrapper, with mutation `gcTime: 0`. Query keys never contain secrets, and toasts show fixed text only.
- **CSRF token:** it lives in memory only.
- **`safeNextPath`:** it handles `//`, `/\`, control characters and cross-origin resolution correctly.
- **Scripts:** they use `set -euo pipefail` and `$LASTEXITCODE` checks. No `|| true` appears. Passwords reach `create-admin` via stdin and never via argv. Postgres is published on `127.0.0.1` only.

**Key concerns:**
- **Blocker:** a redirect loop locks the user out whenever the backend rejects a session whose cookie is still present. Idle timeout (12 h) is shorter than the cookie max-age (7 days), so this happens in normal use.
- **Other problems:** a very thin CSP, no recovery when the CSRF token goes stale, 422 errors that are silently dropped, relative times shown in the future, a Postgres healthcheck that reports ready before init finishes, and Playwright traces that write the e2e admin password to disk.

## Critical Issues

### FE-CR-01: Stale session cookie causes an infinite /login <-> / redirect loop (user locked out)

**Status:** fixed in 96e7ce5 (tests da717cd, quick task 261208-n6d; Playwright case added but not yet run, see 261208-n6d-SUMMARY)

**File:** `platform/frontend/src/lib/proxy-logic.ts:11`, `platform/frontend/src/proxy.ts:10-15`, `platform/frontend/src/lib/api/client.ts:14-22`, `platform/frontend/src/components/app-sidebar.tsx:91-99`

**Issue:**
- `decideRedirect` sends any request for `/login` that carries the `aiscp_session` cookie to `/`.
- The backend never clears the cookie when it rejects a session. `require_session` simply raises 401 (`identity/dependencies.py:40-53`). The cookie is set with `max_age = session_absolute_days` (`identity/router.py:32-33`, 7 days), but the server-side session dies after `session_idle_minutes = 720`. It also dies on revocation, a DB reset, or a lockout/password change.
- Once that happens:
  1. The app layout calls `/api/v1/auth/me`, which returns 401.
  2. `handleUnauthorized` hard-redirects to `/login?next=...`.
  3. `proxy.ts` sees the cookie and redirects to `/`.
  4. `/me` returns 401 again. `window.location.pathname` is now `/`, not `/login`, so `handleUnauthorized` redirects again. This repeats forever.
- The user cannot reach the login form until they delete the cookie by hand or 7 days pass.
- `AppSidebar.logout` has the same problem. A logout that returns 401 is handled as "already gone", but the protected `/logout` route never reaches `delete_cookie`, so the cookie survives and the loop starts.
- No test covers "cookie present but session invalid". The proxy-logic tests only check that a cookie is present.

**Fix:** The backend should clear the cookie on every 401 from `require_session`, and the frontend should stop bouncing away from `/login` once the backend has rejected the session.

1. Backend (preferred, authoritative): attach `Set-Cookie: aiscp_session=; Max-Age=0; Path=/; HttpOnly; SameSite=Lax` to the 401 problem response from `require_session`, for example via `UnauthorizedError(headers=...)`.
2. Frontend, defence in depth: when the client already knows the session is dead, do not let the proxy send `/login` away. For example:
   ```ts
   // client.ts handleUnauthorized
   hardRedirect(`/login?reason=expired&next=${encodeURIComponent(here)}`);
   // proxy-logic.ts
   if (pathname === "/login") return hasSessionCookie && !searchParams.has("reason") ? "/" : null;
   ```
   Alternatively, drop the "cookie present on /login -> /" redirect altogether, since it is purely cosmetic.
3. Add a Playwright test: log in, delete the server-side session (or expire it), reload, and expect the login form to appear.

## Warnings

### FE-WR-01: CSP is only `frame-ancestors 'none'`, with no XSS defence-in-depth on a page that accepts secrets

**File:** `platform/frontend/src/lib/security-headers.ts:5`

**Issue:** The settings page accepts GitHub PATs and AI API keys. The only CSP directive is `frame-ancestors`. There is no `script-src`, `object-src`, `base-uri`, `form-action` or `connect-src`. Any future HTML-injection bug, or a compromised dependency that loads remote script, could read secret inputs as they are typed and send them to any host. `Permissions-Policy` and HSTS (for non-dev deployments) are also missing.

**Fix:** Add a nonce-based CSP from `proxy.ts`, as Next documents. At minimum, add a static policy:
```ts
{ key: "Content-Security-Policy", value: "default-src 'self'; script-src 'self' 'nonce-{n}' 'strict-dynamic'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'" }
```
Add `Permissions-Policy: camera=(), microphone=(), geolocation=()`. Add HSTS when served over https.

### FE-WR-02: Stale CSRF token (session rotated in another tab) leaves every save failing with a misleading message and no recovery

**File:** `platform/frontend/src/lib/api/settings.ts:157`, `platform/frontend/src/app/(app)/layout.tsx:15-19,42`, `platform/frontend/src/lib/api/client.ts:24-31`

**Issue:**
- The CSRF token is read only as a side effect of the `["me"]` queryFn, with `staleTime: 60_000` and `refetchOnWindowFocus: false`.
- Suppose the user logs out and back in from another tab. The shared cookie now names a new session, but this tab still holds the old CSRF token.
- Every mutation then gets a 403. `saveErrorMessage` maps every 403 to "Your session has expired. Log in again to continue.", but nothing redirects or refetches. The session is actually valid, so the user is stuck until they reload by hand.
- A 403 `origin-rejected` produces the same misleading copy.

**Fix:** In `sessionMiddleware.onResponse`, when a 403 problem's `type` is the CSRF failure, call `queryClient.invalidateQueries({ queryKey: ["me"] })`, or `GET /api/v1/auth/csrf` and `setCsrfToken` the result. Then show "Your security token was refreshed. Try again." Only show "session expired" for 401. Tell CSRF 403s apart from `origin-rejected` 403s by problem `type`.

### FE-WR-03: AI provider form silently drops server 422 errors for fields it does not render (e.g. `provider`)

**File:** `platform/frontend/src/components/settings/ai-provider-section.tsx:26,73-75`

**Issue:**
- `Errors` only renders `model`, `base_url` and `api_key`.
- If the backend returns a 422 whose `loc` is `["body","provider", ...]` (an enum mismatch after a schema change, or a provider-specific validator), `fieldOnlyErrors` returns `{provider: "..."}`.
- That object is non-empty, so `setErrors(rest)` runs and `setFormError` does not. Nothing is shown, and the API key input has already been cleared. The save fails silently.
- `scanning-section.tsx:79` has the same pattern, hidden behind an `as Errors` cast: any key outside the four rendered fields disappears.

**Fix:** Route unknown keys to the form-level alert:
```ts
const rest = fieldOnlyErrors(error);
const known = pick(rest, ["model", "base_url", "api_key"]);
if (Object.keys(known).length > 0) setErrors(known);
if (Object.keys(known).length !== Object.keys(rest).length || !Object.keys(known).length)
  setFormError({ message: saveErrorMessage(error), requestId: error instanceof ApiError ? error.requestId : null });
```

### FE-WR-04: Relative timestamps render in the future ("Checked in 12 seconds", "Last updated in 8 seconds")

**File:** `platform/frontend/src/lib/relative-time.ts:12-29`, used at `platform/frontend/src/components/health-card.tsx:48,108,119` and `platform/frontend/src/components/settings/secret-field.tsx:115`

**Issue:**
- `useNow` only ticks every 15 s, while queries refetch every 30 s or right after a save. `dataUpdatedAt` (and a server `updated_at` just written) is therefore usually later than the cached `now`.
- `formatRelative` then gets a positive diff and prints "in N seconds".
- Server/client clock skew causes the same thing for `updated_at`.

**Fix:** Clamp to the past: `const diffSeconds = Math.min(0, Math.round((then - now) / 1000));`. Alternatively, render with `Math.max(now, Date.now())`.

### FE-WR-05: Background refetch failure unmounts the whole settings form and discards unsaved edits

**File:** `platform/frontend/src/components/settings/settings-view.tsx:37-39` (same pattern in `configuration-card.tsx:111`)

**Issue:**
- Every save calls `invalidateQueries(["settings"])`.
- In TanStack Query v5, if that refetch fails (backend restart, a transient 5xx), `isError` becomes `true` even though `data` is still present.
- `SettingsView` then swaps all three cards for `QueryError`. The cards hold `useState` copies of the form, so any unsaved edits in the other two cards are lost.

**Fix:** Show the error state only when there is no data: `if (settings.isError && !settings.data)`. Show a non-blocking inline alert when `settings.isError && settings.data`.

### FE-WR-06: Postgres healthcheck reports healthy during init, so `up --wait` returns before init scripts finish

**File:** `platform/compose.yaml:22-23`, `platform/scripts/db-up.sh:19-33`, `platform/scripts/db-up.ps1:15-33`

**Issue:**
- `pg_isready` with no `-h` connects over the Unix socket.
- On a fresh volume, the official entrypoint runs `/docker-entrypoint-initdb.d` against a temporary server that listens on the socket only (`listen_addresses=''`). The healthcheck therefore passes during init.
- `docker compose up --wait` returns, and `db-up` immediately runs `SELECT ... pg_database` / `CREATE DATABASE`. That can race the init script's `CREATE DATABASE aiscp_test` and fail with "already exists". If it does, `ON_ERROR_STOP` aborts the init script and leaves a half-initialized volume.
- It can also connect while the temporary server is shutting down, before the real server comes up.
- Callers that use TCP (migrate, e2e) can likewise start before the real server listens.

**Fix:** Probe TCP, which the temporary server does not listen on:
```yaml
test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U \"$${POSTGRES_USER}\" -d \"$${POSTGRES_DB}\""]
```
Also make the creates race-tolerant. Since the init script already creates both databases, either keep the idempotent check only in db-up, or drop the DBs from the init script.

### FE-WR-07: Playwright traces and screenshots write the e2e admin password and canary secrets to disk (inside OneDrive)

**File:** `platform/frontend/playwright.config.ts:19-21`

**Issue:**
- `trace: "retain-on-failure"` records the network log, including request bodies. That covers `POST /auth/login {email, password}` and the PUTs carrying `GITHUB_CANARY` / `AI_KEY_CANARY`. It also records DOM snapshots of filled password inputs.
- On any failure, these go into `test-results/` and `playwright-report/` under the OneDrive-synced repo.
- This contradicts the guarantee in `e2e.sh`/`e2e.ps1` that the admin password is "never written to disk". The password is ephemeral, but the same config would also capture real tokens if someone points the suite at a real stack.

**Fix:** Use `trace: "off"` by default, with an explicit opt-in env var. Alternatively, write traces outside the repo (`outputDir` under `os.tmpdir()`) and delete them in `e2e.sh` cleanup. Document that the traces contain credentials.

### FE-WR-08: `e2e.ps1` readiness loop aborts immediately under PowerShell 7

**File:** `platform/scripts/e2e.ps1:111-116`

**Issue:**
- In PowerShell 6+, `Invoke-WebRequest` throws `HttpRequestException` (connection refused) or `HttpResponseException` (503), not `System.Net.WebException`.
- Under `$ErrorActionPreference = 'Stop'`, the first poll before the stack is ready therefore throws past the typed `catch`, and the run fails with a misleading error.
- The script only works when started with Windows PowerShell 5.1 (`powershell -File`). `pwsh -File` is a common way to run it.

**Fix:** Catch broadly in the polling loop and check the status code:
```powershell
try { $resp = Invoke-WebRequest ... ; if ($resp.StatusCode -eq 200) { break } }
catch { <# not ready yet: refused / 503 / timeout #> }
```
Alternatively, add `#Requires -Version 5.1` together with an explicit `$PSVersionTable` check.

### FE-WR-09: Logout clears the query cache before navigating, which triggers a 401 refetch and a competing hard redirect

**Status:** fixed in 96e7ce5 (tests da717cd, quick task 261208-n6d)

**File:** `platform/frontend/src/components/app-sidebar.tsx:97-99`

**Issue:**
- `queryClient.clear()` runs while `AppLayout` (which observes `["me"]`) is still mounted.
- The re-render rebuilds the query and refetches `/auth/me` against the now-deleted cookie, which returns 401. `handleUnauthorized` then calls `window.location.assign('/login?next=/settings')`, racing the `router.replace("/login")`.
- The result is a full page reload with a spurious `next`. In the stale-cookie case (FE-CR-01) this feeds the loop.

**Fix:** Navigate first and clear afterwards:
```ts
setCsrfToken(null);
hardRedirect("/login");   // full navigation drops in-memory state anyway
```
Alternatively, call `queryClient.cancelQueries()` and `removeQueries()` after the route change completes.

## Info

### FE-IN-01: Rewrite destination is baked in at build time

**File:** `platform/frontend/next.config.ts:7,22-24`

**Issue:** `rewrites()` is evaluated during `next build` and serialized into the routes manifest. Setting `AISCP_BACKEND_URL` only when running `next start` is silently ignored.

**Fix:** Document that it must be set at build time, or proxy at runtime in `proxy.ts`.

### FE-IN-02: Login page drops `next` when it redirects away because of a cookie

**File:** `platform/frontend/src/proxy.ts:14`

**Issue:** When a request for `/login?next=/settings` carries a cookie, the proxy redirects to a bare `/` and `next` is lost. This is minor compared with FE-CR-01, but the fix for FE-CR-01 should preserve `next` (run it through `safeNextPath`).

### FE-IN-03: Login form maps every 403 to "session expired"

**File:** `platform/frontend/src/components/login-form.tsx:84-85`

**Issue:** A 403 on `/auth/login` can only be an `origin-rejected` failure, since login has no session. Telling the user their session expired is misleading.

**Fix:** Use the generic copy, or a "request blocked by origin check" message.

### FE-IN-04: Remove-credential dialog keeps a stale error after reopening

**File:** `platform/frontend/src/components/settings/secret-field.tsx:32-46`

**Issue:** `error` is reset only in `confirm`. If the user closes the dialog after a failure and opens it again, the old error is still shown.

**Fix:** Reset it in `onOpenChange` when the dialog opens.

### FE-IN-05: Scanner category labels are not clickable labels

**File:** `platform/frontend/src/components/settings/scanning-section.tsx:123-130`

**Issue:** The checkbox is named via `aria-labelledby` on a `<span>`, so clicking the text does nothing. Field errors (`FieldMessage`) are not live regions, and focus is not moved to the first invalid field after client-side validation fails.

**Fix:** Use `<Label htmlFor>` with an `id` on the Checkbox. Add `role="alert"` to `FieldMessage`, or focus the first invalid field.

### FE-IN-06: `backend-gates.sh` create_all guard passes silently if grep errors

**File:** `platform/scripts/backend-gates.sh:16`

**Issue:** `if grep -rn 'create_all' src` treats exit status 2 (an error, such as a missing `src`) the same as "no match".

**Fix:** Capture the exit status and fail on anything greater than 1.

### FE-IN-07: smoke-proxy usage text uses an email domain the backend rejects

**File:** `platform/scripts/smoke-proxy.mjs:5`

**Issue:** The example uses `e2e-admin@aiscp.local`, but QUICKREF notes that `.local` is rejected by email validation. The script itself is driven with `aiscp.example`.

**Fix:** Change the example to `e2e-admin@aiscp.example`.

---

_Reviewed: 2026-12-08T10:50:26Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_

