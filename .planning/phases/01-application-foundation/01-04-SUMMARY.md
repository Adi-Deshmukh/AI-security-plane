---
phase: 01-application-foundation
plan: 04
subsystem: identity
tags: [auth, argon2id, sessions, csrf, lockout, audit, cli, tdd]
requires: [01-02, 01-03]
provides:
  - "aiscp.identity.passwords: hash_password, verify_password (never raises), needs_rehash, dummy_verify, validate_password_policy, WeakPasswordError, DENY_LIST, MIN_PASSWORD_LENGTH"
  - "aiscp.identity.tokens: new_session_token, hash_token, derive_csrf_token(session_secret, raw), csrf_matches(expected, supplied)"
  - "aiscp.identity.repository: UserRepository, MembershipRepository, SessionRepository, DeletedSession"
  - "aiscp.identity.service: AuthService(session, settings, clock).authenticate/create_session/resolve_session/logout; LoginSuccess|LoginFailed|LoginLocked (LoginOutcome); IssuedSession; ResolvedSession; AdminBootstrapService.create_admin; normalize_email; AdminExistsError, InvalidEmailError, WeakPasswordError, MissingMembershipError; ADMIN_BOOTSTRAP_LOCK_KEY; utcnow"
  - "aiscp create-admin --email (getpass twice, exit 2 on mismatch/weak/exists/invalid email/config error)"
affects: [01-05]
tech-stack:
  added: []
  patterns: [flush-only services (caller commits), injected clock for time-based logic, SELECT FOR UPDATE on login, transaction-scoped advisory lock for bootstrap]
key-files:
  created:
    - platform/backend/src/aiscp/identity/passwords.py
    - platform/backend/src/aiscp/identity/tokens.py
    - platform/backend/src/aiscp/identity/repository.py
    - platform/backend/src/aiscp/identity/service.py
    - platform/backend/tests/unit/test_passwords.py
    - platform/backend/tests/unit/test_tokens.py
    - platform/backend/tests/integration/test_auth_service.py
    - platform/backend/tests/integration/test_create_admin.py
  modified:
    - platform/backend/src/aiscp/cli.py
decisions:
  - "Attempts made while an account is locked audit auth.login.failed with reason 'locked' (password not verified, no new auth.lockout event)"
  - "Failed-login audit events have no actor (target_type=user, target_id=user id); unknown-account failures have neither target nor email"
  - "create_admin serialises concurrent runs with pg_advisory_xact_lock(ADMIN_BOOTSTRAP_LOCK_KEY); the key must differ from TEST_DB_LOCK_KEY (tested)"
  - "Admin email normalised as email-validator normalized form lower-cased; special-use TLDs such as .test are rejected by email-validator"
  - "create_session raises MissingMembershipError if a user has no membership (data invariant; plan 05 maps it to a 500)"
metrics:
  duration: ~45min
  completed: 2026-12-08
  tasks: 2
  files: 9
---

# Phase 1 Plan 04: Identity domain (passwords, sessions, lockout, create-admin) Summary

HTTP-free single-user identity domain: argon2id hashing with rehash and dummy verify, a 5-in-15-minutes DB-backed lockout, server-side sessions that store only `sha256(token)` with 12 h sliding idle and 7 d absolute expiry, HMAC-derived CSRF tokens, audited login/lockout/logout, and an `aiscp create-admin` CLI that reads the password only through `getpass`.

## What was built

- **passwords.py**: one module-level `PasswordHasher()` (argon2id, RFC 9106 low-memory defaults). `verify_password` maps `VerificationError`/`InvalidHashError` to `False`. `dummy_verify` runs a real verify against a lazily created, cached hash. The policy requires at least 12 characters, rejects a 23-entry case-insensitive deny-list, and rejects passwords equal to the email local part. Error messages are fixed strings.
- **tokens.py**: `secrets.token_urlsafe(32)` tokens (43 chars), SHA-256 hashing, `base64url(HMAC-SHA256(secret, b"csrf|" + raw))` unpadded. `csrf_matches` compares bytes with `hmac.compare_digest` and rejects `None` or empty values. Because it compares bytes, non-ASCII input does not raise `TypeError`.
- **AuthService.authenticate**: takes the user row with `SELECT ... FOR UPDATE` plus `populate_existing`, and returns an outcome without raising.
  - A locked account returns `LoginLocked(ceil(seconds left))` and the password is never verified.
  - Failures older than the window reset the counter. The 5th failure sets `locked_until`, resets the counter and audits `auth.lockout` once.
  - On success the counters are reset, `last_login_at` is set, the hash is rehashed when outdated, and `auth.login.succeeded` is audited.
  - Every write is flushed on the caller's session only. Tests patch `core.db.session_scope`, `get_engine` and `create_engine` to raise, and the code never calls them.
- **Sessions**: `create_session` stores the hash, `last_seen_at`, `idle_expires_at = min(now+12h, absolute)` and `absolute_expires_at = now+7d`. `resolve_session` deletes expired rows and returns `None`. Otherwise it slides the idle expiry, never past the absolute limit, and returns the scope, email and CSRF token. `logout` uses `DELETE ... RETURNING`, audits only when a row was deleted, and is idempotent.
- **AdminBootstrapService.create_admin** runs these steps in order:
  1. Normalise the email.
  2. Check the password policy.
  3. Take the advisory transaction lock.
  4. Refuse if any user exists.
  5. Create the user and the owner membership in `DEFAULT_ORGANIZATION_ID`.
- **CLI `create-admin --email`**: prompts twice with `getpass`, prints "Passwords do not match." on mismatch, checks the policy before touching the DB, then `load_settings()` and `session_scope(settings)`. It prints `Admin created: <email>`. Known errors go to stderr with exit 2. There is no `--password` option, and a test checks both that argparse rejects it and that it is missing from `--help`.

## Verification

- `uv run pytest tests/unit/test_passwords.py tests/unit/test_tokens.py`: 27 passed
- `uv run pytest tests/integration/test_auth_service.py tests/integration/test_create_admin.py`: 35 passed (real Postgres `aiscp_test`)
- `bash platform/scripts/backend-gates.sh`: exit 0. ruff check and format clean, `mypy --strict` clean on 45 files, `alembic upgrade head` + `alembic check` clean, **230 passed** (up from 168). There is 1 pre-existing starlette TestClient deprecation warning.

## TDD Gate Compliance

- Task 1: RED `7960d43` (test) then GREEN `0a02020` (feat)
- Task 2: RED `4dda0e9` (test) then GREEN `9deb4af` (feat)

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Advisory-lock key collision caused a hang**
- **Found during:** Task 2 GREEN
- **Issue:** The first admin-bootstrap lock key (`0x4149_5343_0001`) was equal to `TEST_DB_LOCK_KEY`. `pg_advisory_xact_lock` in `create_admin` blocked forever behind the session-level lock held by the test fixture, and the same would happen whenever the gate script holds the lock. Two stuck pytest runs were killed and their backends terminated.
- **Fix:** The key is now the public constant `ADMIN_BOOTSTRAP_LOCK_KEY = 0x4149_5343_0101`, with a comment, and a regression test asserts that it differs from `TEST_DB_LOCK_KEY`.
- **Files:** `identity/service.py`, `tests/integration/test_create_admin.py`
- **Commit:** 9deb4af

**2. [Rule 1 - Test bug] Test corrections after RED**
- `argon2.PasswordHasher` attributes are read-only (slots). The dummy-verify spy now patches `passwords.verify_password` and asserts that a real verify returned False.
- The email-local-part policy test used "administrator", which is also deny-listed. It now uses a non-deny-listed local part, so it really tests the local-part rule.
- The absolute-expiry test jumped 6 days 23 hours with no activity, so it hit idle expiry first. It now stays active every 6 hours and then crosses the absolute limit while the idle window is still open.
- mypy-only fixes: a module import for the getpass patch, and an unused `type: ignore` removed.
- **Commits:** 0a02020, 9deb4af

**3. [Rule 2 - Correctness] Concurrency guard for admin bootstrap**
- **Issue:** The plan's "refuses when any user exists" check is a race between two concurrent `create-admin` runs. The unique index only catches identical emails.
- **Fix:** `create_admin` takes a transaction-scoped advisory lock before counting users.

### Interpretation choices

- The plan text says both "audit nothing new" while locked and lists failure reason "locked". Locked attempts write `auth.login.failed {"reason": "locked"}` but never a second `auth.lockout`, so attempts made during a lockout stay attributable (T-01-22).

## Known Stubs

None.

## Threat Flags

None. All new surface (CLI password entry, credential input, session storage) is covered by T-01-17..T-01-23.

## Self-Check: PASSED

- All 9 key files exist; commits 7960d43, 0a02020, 4dda0e9 and 9deb4af are present in `git log`.
