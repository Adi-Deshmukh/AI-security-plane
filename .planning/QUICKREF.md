# Backend Quick Reference (agents: read this before re-reading source files)

Keep each entry to 3-4 lines. Update an entry when its file's public surface changes.
Root: `platform/backend/src/aiscp/`. Tests: `platform/backend/tests/`.

## Environment / gates
- Git Bash: `source platform/scripts/dev-env.sh`; PowerShell: `. .\platform\scripts\dev-env.ps1`. Never read `~/.config/aiscp/backend.env`.
- Gate: `bash platform/scripts/backend-gates.sh` (ruff check, ruff format --check, mypy --strict src tests, alembic upgrade+check, pytest). 483 tests after 01-10.
- Python writes on Windows: use `newline="\n"` with `write_text`; ruff line length is 100.

## core/
- `config.py`: `Settings` (pydantic-settings, `AISCP_*`, `extra=forbid`); fields incl. `env`, `database_url: SecretStr`, `encryption_keys: SecretStr`, `active_key_id`, `session_secret`, lockout/session minutes. `Settings.key_ring() -> KeyRing(keys: Mapping[str, bytes], active_key_id)` (cached, repr ids only). `ConfigError`, `parse_key_ring`, `get_settings()`.
- Test Settings: `Settings(_env_file=None, env="test", database_url="postgresql+psycopg://u:pw@127.0.0.1:5432/unused", encryption_keys=f"k1:{b64(32 random bytes)}", active_key_id="k1", session_secret=<b64 32>)` (add `# type: ignore[arg-type]` on SecretStr args).
- `errors.py`: `AppError(detail=None, *, headers=None, extra=None)` (`extra` = non-secret problem members, cannot override standard keys) -> `BadRequestError` 400, `UnauthorizedError` 401, `ForbiddenError` 403, `NotFoundError` 404, `ConflictError` 409, `TooManyRequestsError` 429. RFC 9457 via `install_exception_handlers(app)`; 422 body has only `loc`+`msg` (never input; `extra_forbidden` loc drops the client key). psycopg `UniqueViolation` IntegrityError -> 409 problem (lost first-write race); other IntegrityErrors -> 500.
- `db.py`: `create_db_engine(url)`, `get_engine(settings)`, `SessionFactory`, `session_scope(settings)`, `get_db()` dependency. `base.py`: `Base`, `uuid_pk` (uuid7 default), `CreatedAtMixin`, `TimestampMixin` (updated_at onupdate now()), `sql_in_list`.
- `logging.py`: `configure_logging(settings)`, `get_logger(name)`; structlog JSON + redaction. `scope.py`: `Scope(organization_id, user_id)` frozen; `DEFAULT_ORGANIZATION_ID`.
- `crypto.py` (01-06): `SecretBox(key_ring).encrypt(str, aad) -> Sealed(key_id, nonce, ciphertext)`, `.decrypt(sealed, aad) -> str`; `build_aad(org_id, kind, row_id)`; `UndecryptableError` (fixed message).
- `main.py`: `create_app(settings=None)`, `API_PREFIX="/api/v1"`; routers mounted in `# --- routers ---`. Middleware outer->inner: RequestContext -> SecurityHeaders -> OriginCheck -> TrustedHost -> app. Settings live on `app.state.settings`.
- `routing.py` (01-05): `public_router(**kw)`, `protected_router(**kw)` (adds `require_session` + `require_csrf`). ALL routers come from these; new public routes must be added to `PUBLIC` in `tests/api/test_route_security.py`.
- `origin.py`: `OriginCheckMiddleware(allowed_origins)` 403 `origin-rejected` for unsafe `/api/` requests (Origin, else Referer). `security_headers.py`: nosniff on `/api/`, `Cache-Control: no-store` on `/api/v1/auth[/...]` and `/api/v1/settings[/...]`.

## domains
- `health/`: `GET /api/v1/health/live`, `/ready` (200/503 `HealthReady{status, checks{database, migrations}}`); `service.script_heads()` (monkeypatchable), `ALEMBIC_INI`.
- `identity/dependencies.py` (01-05): `require_session` (cookie -> `request.state.auth: ResolvedSession`, 401), `require_csrf` (`X-CSRF-Token`, 403), `get_scope`; aliases `CurrentSession`, `CurrentScope`, `AppSettings` (= `app.state.settings`).
- `identity/router.py`: `POST /auth/login` (public; commits before 401/429), `POST /auth/logout` 204, `GET /auth/me` -> `AuthState{email, csrf_token}`, `GET /auth/csrf`. Schemas in `identity/schemas.py`.
- `audit/service.py`: `AuditService(session).record(*, organization_id: UUID|Scope, action, actor_user_id=None, target_type=None, target_id=None, metadata=None, request_id=None)`; rejects unknown actions and secret-like metadata keys. Actions: `auth.login.succeeded|failed`, `auth.lockout`, `auth.logout`, `credential.set|replaced|removed`, `ai_config.updated`, `scanning_preferences.updated`.
- `identity/service.py`: `AuthService(session, settings, clock=)` -> `authenticate(email, pw) -> LoginSuccess|LoginFailed|LoginLocked`, `create_session(user) -> IssuedSession`, `resolve_session(token) -> ResolvedSession|None`, `logout(token)`. `AdminBootstrapService(session).create_admin(email, pw) -> User`. Services flush, never commit.
- `settings/models.py`: `Credential`(organization_id, kind, key_id, nonce, ciphertext, updated_by), `AIProviderConfig`(provider, model, base_url), `ScanningPreferences`(min_severity, enabled_categories JSONB, excluded_globs JSONB, max_file_size_kb). Constraint names in 01-03-SUMMARY.
- `settings/service.py` (01-06): `CredentialService(session, settings)`: `put(scope, kind, SecretStr, request_id=None) -> CredentialMetadata`, `remove(scope, kind, request_id=None)`, `metadata(scope, kind)`, `reveal_for_internal_use(scope, kind) -> SecretStr`. `AIProviderService.get/update -> AIProviderUpdateResult(config, key_status)`, `ScanningPreferencesService.get/update`, `SettingsOverviewService.get`, `CredentialWriteError`. Schemas in `settings/schemas.py`.
- `settings/router.py` (01-07): protected `/settings`: `GET ''` -> `SettingsOverview`; `GET|PUT|DELETE /credentials/{kind}` (`CredentialKind` path, 204/404 on delete); `PUT /ai-provider` -> overview (key failure: commits config, 400 `config_saved=true`); `GET|PUT /scanning`. `MIN_PROTECTED_ENDPOINTS = 10`.

## tests
- `tests/api/conftest.py`: `make_settings(**overrides)` (in-memory canary Settings on aiscp_test), `api_settings`, `app` (get_db overridden with real commit/rollback semantics on `db_session`), `client` (Origin header set), `admin`, `logged_in_client` (CSRF header installed); helpers `override_db`, `make_client`, `login`. Tests may import these from `tests.api.conftest`.
- `tests/api/test_canary_secret.py`: canary search over all GET routes, writes, 422s, logs (patch `sys.stderr` inside the test body, not a fixture), all text/json/bytea columns. Extend when adding routes that may touch secrets.
- CLI: `aiscp check-config | create-admin --email [--password-stdin] | export-openapi --out PATH`. `--password-stdin` reads one stdin line (terminator stripped only); create-admin has `allow_abbrev=False`. `aiscp.devtools.with_e2e_db -- cmd` runs cmd with the e2e DB URL injected (refuses non-`_e2e`; leading `python` = venv interpreter).
- `tests/fixtures_db.py`: `db_session` (outer txn rolled back; commits become savepoints), `default_org_id`, `migrated_database`. Integration tests in `tests/integration/` auto-get the `db` marker. Wrap expected-failing SQL in `session.begin_nested()`; call `session.expire_all()` after raw SQL UPDATEs.
- Advisory-lock keys: never reuse `TEST_DB_LOCK_KEY` or `ADMIN_BOOTSTRAP_LOCK_KEY`.

## Frontend (platform/frontend, plan 01-08)
- Gate: `bash platform/scripts/frontend-gates.sh` (eslint, tsc --noEmit, vitest; fails on `font-medium` in src). Build: `npm run build`.
- API client: `src/lib/api/client.ts` exports `api` (openapi-fetch, same-origin `/api`, CSRF header injection) and `unwrap`; `ApiError` in `src/lib/api/problem.ts`. Types: `src/lib/api/schema.d.ts` from `npm run gen:api` (after sourcing dev-env; uses `aiscp export-openapi`, no server needed).
- Auth redirect: `src/proxy.ts` -> `decideRedirect` in `src/lib/proxy-logic.ts` (cookie presence only; backend is authoritative). `safe-next.ts` guards open redirects. Security headers in `src/lib/security-headers.ts`.
- UI: shadcn on Base UI in `src/components/ui`; `cn` from `@/lib/utils` (clsx+tailwind-merge). `npx shadcn add` re-adds the `cn` package and wrong imports — re-point to `@/lib/utils` and uninstall it. Tailwind via `@tailwindcss/turbopack`; `shadcn/tailwind.css` vendored at `src/app/shadcn-tailwind.css`.
- Test helpers: `src/test-utils.tsx`; settings fake API `src/components/settings/test-api.ts` (`fakeSettingsApi(overview, overrides)` -> `writes()`), fixtures `src/components/dashboard/fixtures.ts` (`overview()`, `CONFIGURED_OK`). Mock `sonner` `toast.success` via `vi.hoisted`.
- Settings (01-09): `src/lib/api/settings.ts` hooks `useSettingsOverview` (key `["settings"]`), `usePutCredential(kind)`, `useRemoveCredential(kind)`, `useUpdateAIProvider`, `useUpdateScanning` (gcTime 0, invalidate on settled); secrets passed as `oneShotSecret(value)`; `saveErrorMessage`, `fieldErrorsFrom`/`fieldOnlyErrors`, `CREDENTIAL_COPY`.
- Settings UI: `components/settings/` (`SettingsView`, `CredentialSection`, `AIProviderSection`, `ScanningSection`, `SecretField` + `takeSecretInput`, `form-bits`, `validation`, `options`, `CredentialStatusBadge`). Dashboard: `components/dashboard/` (`ConfigurationCard`, `RepositoriesEmpty`). Card titles are `<h2>` inside `CardTitle`.
- E2E (01-10): `bash platform/scripts/e2e.sh` (or `e2e.ps1`) owns the whole stack on aiscp_e2e; admin `e2e-admin@aiscp.example` (`.local` is rejected by email validation). Playwright spec `frontend/e2e/auth-settings.spec.ts` needs `AISCP_E2E_EMAIL`/`AISCP_E2E_PASSWORD`; no `webServer` in `playwright.config.ts`. `scripts/smoke-proxy.mjs <base> <email>` (password via `AISCP_SMOKE_PASSWORD`).
- Run scripts: `run-backend.sh|ps1` (migrate dev DB + uvicorn :8000), `run-frontend.sh|ps1` (`next dev` :3000). Session cookie is `aiscp_session` (not `__Host-`).
