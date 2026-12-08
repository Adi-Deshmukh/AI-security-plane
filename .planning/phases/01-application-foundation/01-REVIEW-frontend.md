---
phase: 01-application-foundation
reviewed: 2026-12-08T10:50:26Z
depth: standard
scope: committed versions at HEAD d0f56cc (git show HEAD:<path>); uncommitted Phase 2 working-tree changes excluded
files_reviewed: 72
files_reviewed_list:
  - platform/compose.yaml
  - platform/frontend/eslint.config.mjs
  - platform/frontend/next.config.ts
  - platform/frontend/package.json
  - platform/frontend/playwright.config.ts
  - platform/frontend/scripts/gen-api.mjs
  - platform/frontend/src/app/(app)/findings/page.tsx
  - platform/frontend/src/app/(app)/layout.tsx
  - platform/frontend/src/app/(app)/page.tsx
  - platform/frontend/src/app/(app)/pipelines/page.tsx
  - platform/frontend/src/app/(app)/repositories/page.tsx
  - platform/frontend/src/app/(app)/settings/page.tsx
  - platform/frontend/src/app/layout.tsx
  - platform/frontend/src/app/login/page.tsx
  - platform/frontend/src/app/providers.tsx
  - platform/frontend/src/components/app-sidebar.tsx
  - platform/frontend/src/components/dashboard/configuration-card.tsx
  - platform/frontend/src/components/dashboard/fixtures.ts
  - platform/frontend/src/components/dashboard/repositories-empty.tsx
  - platform/frontend/src/components/health-card.tsx
  - platform/frontend/src/components/login-form.tsx
  - platform/frontend/src/components/page-header.tsx
  - platform/frontend/src/components/placeholder-page.tsx
  - platform/frontend/src/components/placeholders.ts
  - platform/frontend/src/components/query-error.tsx
  - platform/frontend/src/components/settings/ai-provider-section.tsx
  - platform/frontend/src/components/settings/credential-section.tsx
  - platform/frontend/src/components/settings/form-bits.tsx
  - platform/frontend/src/components/settings/options.ts
  - platform/frontend/src/components/settings/scanning-section.tsx
  - platform/frontend/src/components/settings/secret-field.tsx
  - platform/frontend/src/components/settings/settings-view.tsx
  - platform/frontend/src/components/settings/status-badge.tsx
  - platform/frontend/src/components/settings/test-api.ts
  - platform/frontend/src/components/settings/validation.ts
  - platform/frontend/src/components/status-badge.tsx
  - platform/frontend/src/components/theme-toggle.tsx
  - platform/frontend/src/hooks/use-mobile.ts
  - platform/frontend/src/lib/api/client.ts
  - platform/frontend/src/lib/api/problem.ts
  - platform/frontend/src/lib/api/settings.ts
  - platform/frontend/src/lib/auth.ts
  - platform/frontend/src/lib/navigation.ts
  - platform/frontend/src/lib/proxy-logic.ts
  - platform/frontend/src/lib/query-client.ts
  - platform/frontend/src/lib/relative-time.ts
  - platform/frontend/src/lib/safe-next.ts
  - platform/frontend/src/lib/security-headers.ts
  - platform/frontend/src/lib/utils.ts
  - platform/frontend/src/proxy.ts
  - platform/frontend/src/test-utils.tsx
  - platform/frontend/tsconfig.json
  - platform/frontend/vitest.config.ts
  - platform/frontend/vitest.setup.ts
  - platform/infra/postgres/init/01-create-databases.sh
  - platform/scripts/backend-gates.ps1
  - platform/scripts/backend-gates.sh
  - platform/scripts/db-up.ps1
  - platform/scripts/db-up.sh
  - platform/scripts/dev-env.ps1
  - platform/scripts/dev-env.sh
  - platform/scripts/e2e.ps1
  - platform/scripts/e2e.sh
  - platform/scripts/frontend-gates.ps1
  - platform/scripts/frontend-gates.sh
  - platform/scripts/migrate.ps1
  - platform/scripts/migrate.sh
  - platform/scripts/run-backend.ps1
  - platform/scripts/run-backend.sh
  - platform/scripts/run-frontend.ps1
  - platform/scripts/run-frontend.sh
  - platform/scripts/smoke-proxy.mjs
findings:
  critical: 1
  warning: 9
  info: 7
  total: 17
status: issues_found
---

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

### CR-01: Stale session cookie causes an infinite /login <-> / redirect loop (user locked out)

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

### WR-01: CSP is only `frame-ancestors 'none'`, with no XSS defence-in-depth on a page that accepts secrets

**File:** `platform/frontend/src/lib/security-headers.ts:5`

**Issue:** The settings page accepts GitHub PATs and AI API keys. The only CSP directive is `frame-ancestors`. There is no `script-src`, `object-src`, `base-uri`, `form-action` or `connect-src`. Any future HTML-injection bug, or a compromised dependency that loads remote script, could read secret inputs as they are typed and send them to any host. `Permissions-Policy` and HSTS (for non-dev deployments) are also missing.

**Fix:** Add a nonce-based CSP from `proxy.ts`, as Next documents. At minimum, add a static policy:
```ts
{ key: "Content-Security-Policy", value: "default-src 'self'; script-src 'self' 'nonce-{n}' 'strict-dynamic'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'" }
```
Add `Permissions-Policy: camera=(), microphone=(), geolocation=()`. Add HSTS when served over https.

### WR-02: Stale CSRF token (session rotated in another tab) leaves every save failing with a misleading message and no recovery

**File:** `platform/frontend/src/lib/api/settings.ts:157`, `platform/frontend/src/app/(app)/layout.tsx:15-19,42`, `platform/frontend/src/lib/api/client.ts:24-31`

**Issue:**
- The CSRF token is read only as a side effect of the `["me"]` queryFn, with `staleTime: 60_000` and `refetchOnWindowFocus: false`.
- Suppose the user logs out and back in from another tab. The shared cookie now names a new session, but this tab still holds the old CSRF token.
- Every mutation then gets a 403. `saveErrorMessage` maps every 403 to "Your session has expired. Log in again to continue.", but nothing redirects or refetches. The session is actually valid, so the user is stuck until they reload by hand.
- A 403 `origin-rejected` produces the same misleading copy.

**Fix:** In `sessionMiddleware.onResponse`, when a 403 problem's `type` is the CSRF failure, call `queryClient.invalidateQueries({ queryKey: ["me"] })`, or `GET /api/v1/auth/csrf` and `setCsrfToken` the result. Then show "Your security token was refreshed. Try again." Only show "session expired" for 401. Tell CSRF 403s apart from `origin-rejected` 403s by problem `type`.

### WR-03: AI provider form silently drops server 422 errors for fields it does not render (e.g. `provider`)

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

### WR-04: Relative timestamps render in the future ("Checked in 12 seconds", "Last updated in 8 seconds")

**File:** `platform/frontend/src/lib/relative-time.ts:12-29`, used at `platform/frontend/src/components/health-card.tsx:48,108,119` and `platform/frontend/src/components/settings/secret-field.tsx:115`

**Issue:**
- `useNow` only ticks every 15 s, while queries refetch every 30 s or right after a save. `dataUpdatedAt` (and a server `updated_at` just written) is therefore usually later than the cached `now`.
- `formatRelative` then gets a positive diff and prints "in N seconds".
- Server/client clock skew causes the same thing for `updated_at`.

**Fix:** Clamp to the past: `const diffSeconds = Math.min(0, Math.round((then - now) / 1000));`. Alternatively, render with `Math.max(now, Date.now())`.

### WR-05: Background refetch failure unmounts the whole settings form and discards unsaved edits

**File:** `platform/frontend/src/components/settings/settings-view.tsx:37-39` (same pattern in `configuration-card.tsx:111`)

**Issue:**
- Every save calls `invalidateQueries(["settings"])`.
- In TanStack Query v5, if that refetch fails (backend restart, a transient 5xx), `isError` becomes `true` even though `data` is still present.
- `SettingsView` then swaps all three cards for `QueryError`. The cards hold `useState` copies of the form, so any unsaved edits in the other two cards are lost.

**Fix:** Show the error state only when there is no data: `if (settings.isError && !settings.data)`. Show a non-blocking inline alert when `settings.isError && settings.data`.

### WR-06: Postgres healthcheck reports healthy during init, so `up --wait` returns before init scripts finish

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

### WR-07: Playwright traces and screenshots write the e2e admin password and canary secrets to disk (inside OneDrive)

**File:** `platform/frontend/playwright.config.ts:19-21`

**Issue:**
- `trace: "retain-on-failure"` records the network log, including request bodies. That covers `POST /auth/login {email, password}` and the PUTs carrying `GITHUB_CANARY` / `AI_KEY_CANARY`. It also records DOM snapshots of filled password inputs.
- On any failure, these go into `test-results/` and `playwright-report/` under the OneDrive-synced repo.
- This contradicts the guarantee in `e2e.sh`/`e2e.ps1` that the admin password is "never written to disk". The password is ephemeral, but the same config would also capture real tokens if someone points the suite at a real stack.

**Fix:** Use `trace: "off"` by default, with an explicit opt-in env var. Alternatively, write traces outside the repo (`outputDir` under `os.tmpdir()`) and delete them in `e2e.sh` cleanup. Document that the traces contain credentials.

### WR-08: `e2e.ps1` readiness loop aborts immediately under PowerShell 7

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

### WR-09: Logout clears the query cache before navigating, which triggers a 401 refetch and a competing hard redirect

**File:** `platform/frontend/src/components/app-sidebar.tsx:97-99`

**Issue:**
- `queryClient.clear()` runs while `AppLayout` (which observes `["me"]`) is still mounted.
- The re-render rebuilds the query and refetches `/auth/me` against the now-deleted cookie, which returns 401. `handleUnauthorized` then calls `window.location.assign('/login?next=/settings')`, racing the `router.replace("/login")`.
- The result is a full page reload with a spurious `next`. In the stale-cookie case (CR-01) this feeds the loop.

**Fix:** Navigate first and clear afterwards:
```ts
setCsrfToken(null);
hardRedirect("/login");   // full navigation drops in-memory state anyway
```
Alternatively, call `queryClient.cancelQueries()` and `removeQueries()` after the route change completes.

## Info

### IN-01: Rewrite destination is baked in at build time

**File:** `platform/frontend/next.config.ts:7,22-24`

**Issue:** `rewrites()` is evaluated during `next build` and serialized into the routes manifest. Setting `AISCP_BACKEND_URL` only when running `next start` is silently ignored.

**Fix:** Document that it must be set at build time, or proxy at runtime in `proxy.ts`.

### IN-02: Login page drops `next` when it redirects away because of a cookie

**File:** `platform/frontend/src/proxy.ts:14`

**Issue:** When a request for `/login?next=/settings` carries a cookie, the proxy redirects to a bare `/` and `next` is lost. This is minor compared with CR-01, but the fix for CR-01 should preserve `next` (run it through `safeNextPath`).

### IN-03: Login form maps every 403 to "session expired"

**File:** `platform/frontend/src/components/login-form.tsx:84-85`

**Issue:** A 403 on `/auth/login` can only be an `origin-rejected` failure, since login has no session. Telling the user their session expired is misleading.

**Fix:** Use the generic copy, or a "request blocked by origin check" message.

### IN-04: Remove-credential dialog keeps a stale error after reopening

**File:** `platform/frontend/src/components/settings/secret-field.tsx:32-46`

**Issue:** `error` is reset only in `confirm`. If the user closes the dialog after a failure and opens it again, the old error is still shown.

**Fix:** Reset it in `onOpenChange` when the dialog opens.

### IN-05: Scanner category labels are not clickable labels

**File:** `platform/frontend/src/components/settings/scanning-section.tsx:123-130`

**Issue:** The checkbox is named via `aria-labelledby` on a `<span>`, so clicking the text does nothing. Field errors (`FieldMessage`) are not live regions, and focus is not moved to the first invalid field after client-side validation fails.

**Fix:** Use `<Label htmlFor>` with an `id` on the Checkbox. Add `role="alert"` to `FieldMessage`, or focus the first invalid field.

### IN-06: `backend-gates.sh` create_all guard passes silently if grep errors

**File:** `platform/scripts/backend-gates.sh:16`

**Issue:** `if grep -rn 'create_all' src` treats exit status 2 (an error, such as a missing `src`) the same as "no match".

**Fix:** Capture the exit status and fail on anything greater than 1.

### IN-07: smoke-proxy usage text uses an email domain the backend rejects

**File:** `platform/scripts/smoke-proxy.mjs:5`

**Issue:** The example uses `e2e-admin@aiscp.local`, but QUICKREF notes that `.local` is rejected by email validation. The script itself is driven with `aiscp.example`.

**Fix:** Change the example to `e2e-admin@aiscp.example`.

---

_Reviewed: 2026-12-08T10:50:26Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
