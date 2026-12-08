---
quick_id: 261208-n6d
slug: phase1-review-criticals
status: complete
incomplete_reasons:
  - "bash platform/scripts/e2e.sh was not run to completion: ports 8000 and 3000 were held by the operator's own dev servers (uvicorn and `npm run dev`, started from VS Code terminals at 16:22). The script correctly refuses busy ports. The servers were not stopped because this agent did not start them. The new Playwright case for FE-CR-01 has therefore not been executed."
findings_fixed: [BE-CR-01, BE-WR-06, FE-CR-01, FE-WR-09, BE-WR-03, BE-WR-04]
commits:
  - f22e66e test  BE-CR-01/BE-WR-06 RED
  - 94f470a fix   BE-CR-01/BE-WR-06 GREEN
  - da717cd test  FE-CR-01/FE-WR-09 RED
  - 96e7ce5 fix   FE-CR-01/FE-WR-09 GREEN
  - b4ec2e7 test  BE-WR-03/BE-WR-04 RED
  - 86fd6c7 fix   BE-WR-03/BE-WR-04 GREEN
key-files:
  created:
    - platform/backend/src/aiscp/identity/cookies.py
  modified:
    - platform/backend/src/aiscp/core/db.py
    - platform/backend/src/aiscp/identity/dependencies.py
    - platform/backend/src/aiscp/identity/router.py
    - platform/backend/src/aiscp/settings/schemas.py
    - platform/backend/src/aiscp/settings/service.py
    - platform/frontend/src/lib/proxy-logic.ts
    - platform/frontend/src/proxy.ts
    - platform/frontend/src/lib/api/client.ts
    - platform/frontend/src/components/app-sidebar.tsx
    - platform/frontend/src/components/settings/ai-provider-section.tsx
    - platform/frontend/src/components/settings/validation.ts
decisions:
  - "Logout with a dead session answers 401 with a clearing Set-Cookie (not 204). It comes from require_session, like every other protected route."
  - "/login?reason=expired always shows the login form, even when a cookie is present. Any other /login visit with a cookie still redirects to /."
  - "A first AI config written over an ai_api_key that was stored without a config counts as a destination change, so the unbound key is removed. The UI never creates that state because it sends the key together with the config."
  - "validate_base_url checks only IP-literal hosts. Resolve-time SSRF checks (DNS and redirects) remain a TODO for the outbound AI client, recorded in STATE.md Pending Todos."
completed: 2026-12-08
---

# Quick task 261208-n6d: fix Phase 1 review criticals

All six targeted findings are fixed and covered by tests. The backend and frontend gates pass. The end-to-end suite could not run (see Verification).

## What changed

### Task 1: BE-CR-01 + BE-WR-06 (previous executor, f22e66e / 94f470a)
- `DbSession = Annotated[Session, Depends(get_db, scope="function")]` is now used at every injection site. The request transaction commits before the response is sent, so a commit failure returns a 500 instead of a 2xx.
- `get_db` uses `app.state.settings`.

### Task 2: FE-CR-01 + FE-WR-09 (RED da717cd by previous executor, GREEN 96e7ce5)
- I reviewed the interrupted `identity/cookies.py` and kept it. `set_session_cookie`, `clear_session_cookie` and `session_cookie_clearing_headers` use the same path, HttpOnly, SameSite=Lax and Secure (per env) for both set and clear. `login` and `logout` now use these helpers.
- Every 401 from `require_session` now carries a `Set-Cookie` that clears `aiscp_session`. This covers missing, unknown, expired and revoked sessions. Logout with a dead session returns 401 and also clears the cookie.
- On a 401, the frontend redirects to `/login?reason=expired&next=...` (`safeNextPath` is unchanged). `decideRedirect(pathname, hasCookie, search)` returns null for `/login` when `reason=expired` is present, so the form is always reachable.
- Logout now calls `hardRedirect("/login")` first. It no longer calls `queryClient.clear()` or `router.replace`. When logout gets a 401, it leaves navigation to the API client's 401 handler, which uses `reason=expired`.

### Task 3: BE-WR-03 + BE-WR-04 (RED b4ec2e7, GREEN 86fd6c7)
- `AIProviderService.update` deletes the stored `ai_api_key` when the destination changes without a new key. The destination counts as changed when `provider` or `base_url` differs from the stored config, or when no config existed yet. The deletion is audited as `credential.removed` with metadata `{"kind": "ai_api_key", "reason": "ai_destination_changed"}` and `key_status="removed"`.
  - A change to the model alone keeps the key.
  - A new key sent in the same request replaces the old one.
- `validate_base_url` now rejects:
  - query strings, including a bare `?`
  - any value that `redact_text` would alter
  - IP-literal hosts that are not global unicast. This covers private, link-local (including 169.254.169.254), shared 100.64/10, unspecified, multicast and IPv4-mapped IPv6.
  - non-canonical numeric hosts (decimal, hex, octal or short-form IPv4)

  Loopback is still accepted: `http://localhost:11434/v1` works.
- Frontend AI section:
  - rejects a query-string URL on the client
  - shows a warning when the destination changes while a key is stored
  - shows a toast based on the server response ("AI API key removed because the provider or base URL changed.")

  The fake settings API mirrors the backend rule.

## Deviations
- Task 3 changed an existing test, `test_ai_update_without_key_leaves_key_untouched`. It used to store a key with no config and expect the key to survive the first config write. That is now intentionally a removal. The test now creates the config first and changes only the model. A new test, `test_ai_first_config_without_key_removes_an_unbound_key`, covers the old scenario.
- I also updated `.planning/QUICKREF.md` (db.py, cookies.py, settings service/schemas, frontend auth redirect, gate counts).

## Verification (actual results)
- `platform/scripts/backend-gates.ps1`: exit 0. ruff and ruff format are clean, mypy --strict reports no issues in 91 source files, alembic passes, **586 passed**. `backend-gates.sh` gave the same result.
- `bash platform/scripts/frontend-gates.sh`: exit 0. eslint and tsc are clean, **96 passed** (16 files).
- `bash platform/scripts/e2e.sh`: **PASSED** (orchestrator, after the operator stopped the dev servers): smoke-proxy 11/11, Playwright 2/2 incl. "cookie present but session invalid: the login form stays reachable (FE-CR-01)". Earlier attempt: NOT RUN. It exited 1 immediately with "port 8000 is already in use". PIDs 34508 (uvicorn) and 17280 (next dev) belong to the operator's VS Code terminals. Those servers run without reload, so they still serve the code from before these fixes. To finish verification, stop them and run `bash platform/scripts/e2e.sh`.

## Known Stubs
None.

## Threat Flags
None new. This task narrows existing surface: cookie clearing on 401, key-to-destination binding and stricter URL validation.
