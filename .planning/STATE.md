---
gsd_state_version: 1.0
milestone: v1.0
milestone_name: milestone
status: verifying
stopped_at: Completed quick 261209-aut (auto fix proposals)
last_updated: "2026-12-09T13:49:24.574Z"
last_activity: 2026-12-09
progress:
  total_phases: 6
  completed_phases: 4
  total_plans: 33
  completed_plans: 33
  percent: 67
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-12-08)

**Core value:** A security finding can go from detection to a validated, human-reviewed remediation pull request without the user ever trusting unverified AI output or exposing their credentials.
**Current focus:** Phase 4 — AI Remediation

## Current Position

Phase: 4 (AI Remediation) — EXECUTING
Plan: 10 of 10
Status: Phase complete — ready for verification
Last activity: 2026-12-09

Progress: [██████████] 100%

## Performance Metrics

**Velocity:**

- Total plans completed: 0
- Average duration: -
- Total execution time: 0.0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| - | - | - | - |

**Recent Trend:**

- Last 5 plans: -
- Trend: -

*Updated after each plan completion*
| Phase 01 P01 | 25 min | 2 tasks | 21 files |
| Phase 01 P02 | 45 min | 2 tasks | 10 files |
| Phase 01 P03 | 40min | 2 tasks | 24 files |
| Phase 01 P04 | 45min | 2 tasks | 9 files |
| Phase 01 P06 | 35min | 2 tasks | 8 files |
| Phase 01 P05 | 17min | 3 tasks | 20 files |
| Phase 01 P07 | 25min | 2 tasks | 8 files |
| Phase 01 P09 | 45min | 2 tasks | 20 files |
| Phase 01 P10 | ~75min | 3 of 3 tasks (operator walkthrough approved) | 29 files |
| Phase 04 P01 | 15min | 2 tasks | 14 files |
| Phase 04 P02 | 20 min | 2 tasks | 6 files |
| Phase 04 P03 | 35m | 2 tasks | 7 files |
| Phase 04 P04 | 30m | 2 tasks | 7 files |
| Phase 04 P05 | 35m | 2 tasks | 4 files |

## Accumulated Context

### Roadmap Evolution

- Phase 4 edited: renamed AI Remediation; VAL-01/VAL-02 Docker sandbox deferred to v2 (V2-08); success criteria 4-5 now static re-scan + no-sandbox disclosure
- Phase 5 edited: PR-01/PR-02 amended: accepted + re-scan-not-FAILED remediations publish as draft PRs with not-sandbox-validated disclosure
- Phase 6 added: CI Scan Automation (CI-01..04): opt-in workflow via PR, diff scan in runner, platform imports artifacts by polling Actions API

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- [Init]: Single-user MVP with a hidden seeded organization and `organization_id` on tenant-owned tables (AUTH-08)
- [Init]: GitHub PAT instead of GitHub App for the MVP; requires an ADR (deviation from CLAUDE.md/blueprint)
- [Init]: Layout `platform/backend` (package `aiscp`, env prefix `AISCP_`) and `platform/frontend`; shadcn/ui on Base UI
- [Init]: venv and real `.env` live outside OneDrive (`UV_PROJECT_ENVIRONMENT=~/.venvs/aiscp`)
- [Init]: Test DB is the compose Postgres `aiscp_test` (no testcontainers)
- [Roadmap]: Celery+Redis vs Postgres `SKIP LOCKED` queue decision deferred to Phase 2 (ADR; approval needed if deviating from Celery)
- [Phase 1]: 01-02: unhandled exceptions handled in outermost RequestContextMiddleware so 500s carry X-Request-ID; Exception handler kept as fallback
- [Phase 1]: 01-02: log handler resolves sys.stderr at emit time and never dumps raw records; httpx/httpcore capped at WARNING
- [Phase 1]: 01-02: redaction key rule is substring-based (over-masks by design); patterns include gh[pousr]_ and URL userinfo passwords
- [Phase 01-03]: Migration names wrapped in op.f(): the ck naming convention double-prefixes explicit CHECK names otherwise, and alembic check cannot detect it
- [Phase 01-03]: audit_events is append-only via row UPDATE/DELETE trigger plus statement TRUNCATE trigger; AuditService rejects secret-looking metadata keys recursively
- [Phase 01-03]: Test DB URL guard shared in aiscp.devtools.with_db_lock; pytest session holds pg_advisory_lock(TEST_DB_LOCK_KEY) before resetting aiscp_test; gates run alembic check under the same lock
- [Phase 01]: 01-04: locked login attempts audit auth.login.failed reason=locked; password not verified, no repeat auth.lockout
- [Phase 01]: 01-04: create_admin serialised by pg_advisory_xact_lock(ADMIN_BOOTSTRAP_LOCK_KEY), must differ from TEST_DB_LOCK_KEY
- [Phase 01]: 01-04: AuthService is flush-only; the 01-05 login route must commit before raising 401/429
- [Phase 1]: 01-06: secret request fields masked as SecretStr before validation so ValidationError never holds plaintext
- [Phase 1]: 01-06: AIProviderService is the only AI-key write path (SAVEPOINT; key_status unchanged/saved/failed); decrypt failures -> status=undecryptable, seal failures -> CredentialWriteError
- [Phase 1]: 01-05: route enumeration walks FastAPI's router tree via fastapi.routing.iter_route_contexts (FastAPI >=0.137 nests _IncludedRouter in app.routes); new public routes go in PUBLIC
- [Phase 1]: 01-05: a present Origin header is authoritative; Referer used only when Origin is absent/empty; multiple concurrent sessions per user allowed
- [Phase 1]: 01-05: create_db_engine sets connect_timeout=5s; API get_db override mirrors production commit/rollback so commit-before-raise is proven
- [Phase 1]: 01-07: psycopg UniqueViolation IntegrityError (lost first-write race) -> generic 409 problem; other IntegrityErrors stay 500; no statement text rendered
- [Phase 1]: 01-07: 422 extra_forbidden errors report loc at the parent so a client-supplied key (possibly a pasted secret) is never echoed
- [Phase 1]: 01-07: AppError(extra=...) adds non-secret problem members; PUT ai-provider commits config then returns 400 config_saved=true on key failure
- [Phase 1]: 01-08: Tailwind via @tailwindcss/turbopack (Tailwind Labs, create-next-app default) instead of @tailwindcss/postcss; verified on npm (same maintainers/repo)
- [Phase 1]: 01-08: shadcn-added `cn`/`shadcn` packages removed; utils use clsx+tailwind-merge and shadcn/tailwind.css is vendored. `npx shadcn add` re-adds `cn` — uninstall after each add
- [Phase 1]: 01-08: $typescript override keeps TS 6.0.3 despite openapi-typescript peer ^5; real-browser login via /api rewrite still unverified (plan 10 E2E)
- [Phase 1]: 01-09: secret inputs are uncontrolled and read-and-cleared on submit; mutation variables carry a one-shot secret wrapper (gcTime 0) so no value stays in the TanStack cache
- [Phase 1]: 01-10: create-admin --password-stdin (one stdin line, allow_abbrev=False); e2e DB URL only via aiscp.devtools.with_e2e_db (refuses non-_e2e, never printed)
- [Phase 1]: 01-10: e2e.sh/.ps1 own the stack (refuse busy ports, kill process trees, fail if ports stay busy); E2E admin e2e-admin@aiscp.example (.local rejected)
- [Phase 1]: 01-10: real-browser login via Next /api rewrite verified; aiscp_session cookie HttpOnly+Lax works on http://localhost; SET-05 DOM/response/storage canary passes
- [Phase 1]: 01-09: AI card is one form ("Save AI settings") sending the optional key in PUT /settings/ai-provider; GitHub card uses Save/Replace token; dashboard AI row Configured only with provider + decryptable key
- [Quick 261208-nos]: Alembic revision 0003 is now `0003_repository_token_capability` (repositories.can_write nullable = unknown; connection_status adds `token_invalid`). Phase 3's first migration (03-01) must use the next free revision (0004) with down_revision resolved from `alembic heads`
- [Quick 261208-nos]: `repositories.can_write` is the token's capability: true only when a classic/OAuth token's X-OAuth-Scopes includes `repo` (or `public_repo` on a public repo) and the user's role can push; NULL (unknown) for fine-grained/App tokens. Phase 5 must verify write access when opening a PR and must not treat NULL as write access
- [Quick 261208-nos]: GitHub rate limits raise `ProviderRateLimitedError` -> 429 problem (`code=github_rate_limited`, Retry-After when known) and never change stored repository state; stored PATs must be visible ASCII (422 on save, rejected before any request)
- [Phase 04]: 04-01: Remediation statuses/reason codes/check names are lowercase snake_case in DB and API
- [Phase 04]: 04-01: RemediationLifecycle is session-free; worker (start/requeue/propose/reject/fail) and operator (accept/dismiss/supersede) methods are separate
- [Phase 04]: 04-01: Remediation.checks uses JSONB(none_as_null=True) so Python None cannot bypass patch_states_require_diff
- [Phase 04]: 04-02: build_window masks the whole file before slicing; WindowError codes finding_line_out_of_range / finding_span_too_large map to apply_mismatch / size_limit in the worker
- [Phase 04]: 04-02: parse_proposal is strict (extra=forbid, strict types); every malformed reply maps to schema_invalid with no model text and no retry
- [Phase 04]: 04-03: static re-scan threshold = remediation_new_finding_fail_severity (default low); engine error/abort -> failed, never passed; ending-only diff -> DiffEmpty (no_op)
- [Phase 04]: 04-04: API AI-configured check is presence-only (no decryption); lock order finding -> remediation for request/regenerate and accept/dismiss; supersede+insert in one savepoint
- [Phase 04]: RemediationQueue is a parallel class to JobQueue (worker/queue.py unchanged); is_owned locks finding then remediation, claim/recover use SKIP LOCKED on the remediation row only
- [Phase 04]: read_finding_blob reads one blob from git objects only; symlink/submodule entries returned without reading; oversize -> SourceTooLarge, git errors -> SourceUnavailable (error_class only logged)
- [Phase 04-ai-remediation]: 04-06: the remediation worker returns an _Outcome sum type finalized in one fenced path; client construction errors map to provider_error; run_loop evaluates every worker each cycle to avoid starvation
- [Phase 04-ai-remediation]: 04-07: diff rendering is hand-written (no diff/highlight library) so untrusted diff text stays React text nodes; the static notice overrides Alert's role=alert; unknown reason codes use the documented fallback
- [Phase 04-ai-remediation]: 04-08: Accept is rendered from the server accept_allowed flag only; the status region is always mounted (tabIndex=-1) for post-mutation focus; explanation stays a plain text node with a no-anchor test
- [Phase 04-ai-remediation]: 04-09: the test-only fake remediation LLM is guarded by env != production and the *_test/*_e2e DB suffix at startup; fake attempts are labelled test-fake / fake-remediation-1; the E2E configures then removes a dummy AI key
- [Phase 04-ai-remediation]: 04-10: ADR 0008 records the remediation pipeline with Docker sandbox validation as Planned (V2-08); operator visually approved the AI Fix Proposal card in light and dark themes
- [Phase quick-261209-aut]: 261209-aut: completed scans auto-queue fix proposals for new/reopened findings (cap remediation_auto_max_per_scan=25, severity-ordered); manual Propose button removed; ADR 0008 section 10 updated

### Pending Todos

- Outbound AI client (later phase): resolve the `base_url` host at connect time and on every redirect; refuse private, loopback (outside dev), link-local and metadata addresses before sending the decrypted key. `validate_base_url` only checks IP-literal hosts (review BE-WR-03, quick task 261208-n6d).

### Blockers/Concerns

- Docker Desktop installation in progress (needed for Postgres in Phase 1 and sandbox in Phase 4)
- 01-10 Task 3 operator walkthrough pending: Phase 1 cannot be marked complete until the operator approves
- Verify in Phase 1: ~~FastAPI 422 `input` echo of `SecretStr`~~ (verified by 01-07 canary test); ~~`__Host-` cookie on http://localhost~~ (not applicable: cookie is `aiscp_session`; HttpOnly+Lax verified in Chromium by 01-10 Playwright) (Postgres 18 volume path verified in 01-01: `/var/lib/postgresql`, PGDATA `/var/lib/postgresql/18/docker`; migrations run against it in 01-03)
- Verify in Phase 2: SSE buffering through Next.js rewrites; Celery/billiard support for Python 3.14
- Verify in Phase 4: Docker CLI timeout leaving containers running

## Quick Tasks Completed

| ID | Task | Findings | Commits | Status |
|----|------|----------|---------|--------|
| 261208-n6d | Fix Phase 1 review criticals before Phase 3 | BE-CR-01, BE-WR-06, FE-CR-01, FE-WR-09, BE-WR-03, BE-WR-04 | f22e66e, 94f470a, da717cd, 96e7ce5, b4ec2e7, 86fd6c7 | complete: backend 586, frontend 96, e2e 11/11 smoke + 2/2 Playwright |
| 261208-nos | Fix Phase 2 review warnings Phase 3 depends on | WR-01, WR-02, WR-03, WR-09, WR-10 | 23e2a02, 6c1801d, 4dc04ab, 57c94ad, ddb128b, 3775c52, e6e1113, 1614a54 | complete: backend 621, frontend 109, e2e 11/11 smoke + 2/2 Playwright; adds migration 0003 (Phase 3 uses 0004); WR-04..08 + IN-* open |
| 261209-aut | Automatically generate AI fix proposals after scans | scan-finalize auto-queue (new/reopened only, cap 25/scan), manual Propose button removed | cb650d5, 2c7678a, bb86d72, 4e384b9, 79e373f, e27aebc, abae3d1 | complete: backend 1532 passed (1 unrelated latency-budget flake under load), frontend 196 passed, e2e 3/3 specs passed |
| 261209-u41 | Publish accepted fixes as PRs; operator Merge; branch cleanup | branch from fresh base, reviewed-diff re-apply proof, sha-guarded squash merge, conflict rebuild, update-branch, branch delete; ADR 0009, migration 0008 | 4fed210, a41257f | complete: backend gates green (PR API 16/16, migrations 22/22), frontend 202 passed; e2e not run (dev servers on 8000/3000); not verified on real GitHub |
| 261209-x2e | Auto-fix backlog + auto-PR for AI-detected findings | scans queue never-attempted open findings after new/reopened (cap per scan, skip reasons logged); auto-publish allows N/A originating rule when guards + re-scan PASSED; honest PR body | 1f73054, c30e813, 56ba6e3 | complete: backend 1568 passed, mypy/ruff clean, frontend remediation 55/55; not verified live (API/worker restart pending) |
| 261210-0z1 | Auto-PR for every passing fix; operator only merges or closes | idle-worker publish sweep with persisted backoff (migration 0009); FAILED proposals auto-requeued, never pushed; close-PR endpoint + UI | 202faae, 285d0a7, c6520ff | complete: backend 1584 passed, mypy/ruff clean, frontend remediation 73/73; not verified live (restart pending), e2e not run |
| 261210-1uq | GitHub Actions push trigger -> incremental scan -> fix -> PR | migration 0010 CI columns; workflow auto-installed after first FULL scan (PyNaCl-sealed AISCP_TRIGGER_TOKEN secret); bearer-token POST /api/v1/ci/push (origin-exempt, tunnel host scoped to that path); set-up/reinstall button + badge | 7433712, e4b2fb5, 74b850f, 4a91a8d, 6bd208b, c00c5e9, 8062e75, 47b801b | complete except load flake: backend 1646 passed, 1 failed (scanner latency test, also fails on base commit under load), ruff/mypy clean; frontend vitest 208/208, eslint/tsc clean; dev DB at 0010; not verified against live GitHub |
| 261210-3ng | Stale merged/closed PRs after a scan, push-workflow review, incremental commit label | post-scan PR sync; reopened finding with merged/closed PR gets a fresh attempt; workflow URL refresh + curl retry/secret fixes; migration 0011 scans.commit_subject + FindingOut.origin + Incremental badge | 4a96a9a, 9356fe0, 1c20e19, e0e22e2 | complete: affected backend suites + new tests pass, ruff/mypy clean; frontend vitest 211/211, eslint/tsc clean; full backend suite not run to completion; operator verified live restart |
| 261210-ctm | Analytics page: scanner activity charts | GET /api/v1/analytics/overview (org-scoped, days 30/90/180, UTC buckets, null median, outcomes, current hotspots, AI sums, static-check verdicts); /analytics page with hand-written SVG charts + hidden tables; sidebar entry; docs/API_CONTRACTS.md | 25fa4e0, 8f5e6e5, dae775f | complete: backend gates (ruff, format, mypy, alembic check, pytest 1684 passed); frontend vitest 243/243, tsc/eslint clean; browser/dark-mode visuals not checked |
| 261210-eod | Scroll-driven /product walkthrough | ProductDemo autoplay transport removed; pinned at lg and scrubbed by scroll across 9 stages; clicks scroll to stage (Lenis-aware scrollPageTo); Back/Next fallback below lg and under reduced motion; pinSpacing fix for flex parent; active-pill contrast fix | 6b4c65c | complete: tsc/eslint clean, vitest 245/245, Playwright site + public-to-app 5 passed 2 skipped, headless 1440x900 scroll walk checked |

## Deferred Items

| Category | Item | Status | Deferred At |
|----------|------|--------|-------------|
| *(none)* | | | |

## Session Continuity

Last session: 2026-12-09T13:49:24.535Z
Stopped at: Completed quick 261210-eod (scroll-driven product walkthrough)
Resume file: None
