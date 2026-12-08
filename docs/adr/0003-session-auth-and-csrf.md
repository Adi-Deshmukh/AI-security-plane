# 0003. Server-side session authentication and CSRF model

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

The MVP has one admin user, one backend and a Next.js frontend that proxies `/api/*` to FastAPI
through `rewrites()`, so the browser sees a single origin (`http://localhost:3000`). We need
revocable sessions, protection against CSRF and credential stuffing, and nothing exposed to XSS.

## Decision

### Sessions

- `POST /api/v1/auth/login` verifies the password with argon2id (`argon2-cffi`), rehashing when
  parameters change. Unknown emails still run a dummy verify, so timing does not reveal whether
  an account exists.
- On success the server issues a fresh **opaque 32-byte random token** in a cookie. Only
  `sha256(token)` is stored in the `sessions` table. The raw token is never persisted or logged.
- Cookie attributes: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` when
  `AISCP_COOKIE_SECURE=true` (required when `AISCP_ENV=production`). The name defaults to
  `aiscp_session`. It is deliberately **not** `__Host-` prefixed, because `__Host-` requires
  `Secure` and the local dev stack runs on plain `http://localhost`. Production should set
  `Secure` and may switch to a `__Host-` name.
- Expiry: 12 h idle, 7 days absolute. A new token is issued on every login. Logout deletes the
  session row (server-side revocation, verified by replaying the old cookie and getting 401).
- **No JWT.** With one backend, stateless verification brings no benefit, and revocation would
  need a server-side list anyway.

### CSRF (defence in depth)

1. **Same origin, no CORS.** There is no `CORSMiddleware` at all. The browser only talks to the
   Next origin.
2. **SameSite=Lax** cookies are not sent on cross-site POST/PUT/DELETE.
3. **Origin check:** every unsafe `/api/` request needs an `Origin` (else `Referer`) in
   `AISCP_ALLOWED_ORIGINS`. Otherwise it gets 403 `origin-rejected`. Login is included.
4. **Synchronizer token:** every unsafe request on a protected route needs `X-CSRF-Token` equal
   to `base64url(HMAC-SHA256(AISCP_SESSION_SECRET, "csrf|" + session token))`, compared with
   `hmac.compare_digest`. The token is derived, so nothing extra is stored. The frontend gets it
   from the login response, `GET /auth/me` or `GET /auth/csrf`. Login itself is exempt from the
   token (there is no session yet), but not from the Origin check.

### Deny by default

All routers come from `protected_router()` (session + CSRF dependencies) unless explicitly
`public_router()`. A test walks `app.routes` and asserts 401 for every non-public route.

### Lockout

Five failed attempts per account within 15 minutes lock that account for 15 minutes. The
counter lives in PostgreSQL. No in-memory limiter is used, because it would break with multiple
workers. While locked, login returns `429` with `Retry-After`, and the password is not even
verified. Responses are otherwise generic (no account enumeration).

**Trade-off:** per-account lockout lets anyone who knows the admin email lock the admin out for
15 minutes (a targeted denial of service). We accept this for a localhost single-user MVP. A
network-exposed deployment should add per-IP throttling at the reverse proxy and/or
progressive delays, and offer an admin unlock CLI (Planned).

## Status of implementation

| Item | Status |
|------|--------|
| Sessions, cookie attributes, rotation on login, logout revocation | Implemented |
| Origin check, derived CSRF token, deny-by-default route test | Implemented |
| DB-backed lockout with 429 + Retry-After and UI copy | Implemented |
| Verified in a real browser through the Next `/api` rewrite (Playwright) | Implemented (`platform/scripts/e2e.sh`) |
| Per-IP throttling, unlock CLI, "log out everywhere" UI | Planned |

## Consequences

- Positive: revocable sessions, no tokens readable by JavaScript, layered CSRF defence that
  survives a topology change.
- Negative: every API call touches the `sessions` table. That is irrelevant at single-user
  scale, and a cache can be added later if profiling demands it.
