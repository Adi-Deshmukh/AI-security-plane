---
quick_id: 261210-1uq
slug: github-actions-push-trigger
status: complete-except-load-flake
completed: 2026-12-10
gates:
  backend_pytest: "1646 passed, 1 failed (test_ruleset_latency: load-sensitive; fails identically on base commit 499ca06 under current load)"
  backend_ruff: pass
  backend_ruff_format: pass (242 files)
  backend_mypy_strict: pass (242 files)
  frontend_vitest: "208/208 (32 files)"
  frontend_eslint: pass
  frontend_tsc: pass
  dev_db_migration: "alembic current = 0010 (head)"
---

# Quick 261210-1uq: GitHub Actions push trigger -> incremental scan -> fix -> PR

After a repository's first completed FULL scan, the worker commits
`.github/workflows/aiscp-security.yml` to the default branch and stores a per-repository trigger
token as the `AISCP_TRIGGER_TOKEN` Actions secret (sealed with PyNaCl). Each push to the default
branch calls `POST /api/v1/ci/push` with that bearer token; the platform queues a scan as the
system actor, and the existing auto-remediation / auto-PR pipeline follows.

## Commits

| Hash | Message |
|------|---------|
| 7433712 | feat: repository CI trigger columns, migration 0010 and config |
| e4b2fb5 | feat: CI push-trigger module (workflow render, Actions secret client, install/push service) |
| 74b850f | feat: CI push and install routes |
| 4a91a8d | feat: auto-install the push trigger after the first completed full scan |
| 6bd208b | test: push trigger install, push endpoint, worker hook and end-to-end flow |
| c00c5e9 | feat: push-scan badge and set-up/reinstall button |
| 8062e75 | test: push-scan badge and install dialog component tests |
| 47b801b | docs: document AISCP_PUBLIC_BASE_URL and AISCP_CI_AUTO_INSTALL |

## What was built

- Migration 0010: `repositories.ci_status` (CHECK not_installed/installed/failed), `ci_error`
  (fixed code), `ci_installed_at`, `ci_token_hash` (BYTEA, 32 bytes, unique index),
  `ci_token_last4`; audit action `repository.ci_installed`.
- Config: `AISCP_PUBLIC_BASE_URL` (origin only; path/query/userinfo rejected),
  `AISCP_CI_AUTO_INSTALL` (default true).
- `aiscp/ci/`: `workflow.py` (exact YAML from the plan, `permissions: {}`, no checkout; branch
  and URL validated against strict character sets), `github_ci.py` (Actions public key + secret
  PUT, sealed box), `service.py` (`CiInstallService.install` / `authenticate_push` /
  `handle_push`), `router.py`, `schemas.py`.
- `GitHubPullClient.put_file(blob_sha=None)` creates a file (omits `sha`).
- `ScanService.trigger(system_actor=True)`: `triggered_by` NULL, audit actor NULL,
  metadata `source=ci_push`.
- `ScanWorker`: after the finalize transaction commits, a completed effective-FULL scan
  installs the trigger in its own session; failures log `ci.auto_install.failed` with the code.
- Frontend: `CiStatusBadge` (list + detail), `CiInstallButton` with confirm dialog,
  `useInstallCi`, regenerated `openapi.json` / `schema.d.ts`.

## Deviations from the plan

1. **Push scan uses `before_sha=None, after_sha=None`** instead of the push's before/after.
   The pipeline then diffs from `repo.last_scanned_sha` to the branch head at run time. Passing
   the push's `before` would silently skip commits from a push that coalesced into an active
   scan (push1 A->B running, push2 B->C coalesced, push3 C->D would diff only C->D). The push
   SHAs are logged (`ci.push.accepted`). FULL when `before` is all zeros or the repo has no
   completed scan; an all-zero `after` (branch deletion) is ignored.
2. **Origin check exemption** (not in the plan, required): `OriginCheckMiddleware` rejected the
   Origin-less curl POST with 403. `/api/v1/ci/push` (exact path) is exempt; it is
   bearer-authenticated, never cookie-authenticated, so it is not CSRF-able.
3. **Host scoping** (not in the plan, required): the `AISCP_PUBLIC_BASE_URL` host is accepted
   by the host check only for `/api/v1/ci/push`; every other path on the tunnel host gets
   400/403. The operator does not need to add the tunnel host to `AISCP_ALLOWED_HOSTS`.
4. Bearer-token check is a dependency, so an unauthenticated request gets 401 before any body
   validation (422 only for authenticated callers).
5. A per-repository `pg_try_advisory_xact_lock` prevents two concurrent installs from leaving
   GitHub and the DB with different tokens (409 `install_in_progress`).
6. If the Actions secret was set but the workflow commit failed, the new token hash is kept
   (GitHub already holds it) and `ci_status=failed`.
7. Auto-install also catches unexpected exceptions (logged by class) so the worker loop never
   dies after a committed scan.

## Verification

- Backend full suite: 1646 passed, 1 failed. The failure is
  `tests/unit/scanner/test_ruleset_latency.py::test_full_ruleset_scans_2000_adversarial_lines_within_file_budget`
  (per-file time budget). Scanner code is untouched by this task; the same test fails 3/3 when
  run alone and also fails on the base commit 499ca06 (extracted with `git archive`) while the
  machine sat at ~78% CPU from other processes. Needs a rerun on an idle machine.
- New backend tests: `tests/unit/test_ci_workflow.py`, `tests/unit/test_config.py` (public URL),
  `tests/api/test_ci_install_api.py`, `tests/api/test_ci_push_api.py`,
  `tests/integration/worker/test_ci_push_trigger.py` (includes the end-to-end test: install ->
  push endpoint -> incremental scan of the pushed fixture commit -> remediation queued for the
  new `secret.py` finding). All pass.
- ruff check, ruff format --check, mypy --strict: clean (242 files).
- Frontend: vitest 208/208, eslint clean, tsc clean.
- Dev DB: `alembic upgrade head` -> 0010.

## Not verified

- Live GitHub: no real repository, PAT, Actions run or tunnel was used. Behaviour against the
  real Actions secrets and contents APIs (including branch protection and the exact status
  GitHub returns when a PAT lacks the `workflow` scope) is covered only by the fake.
- Running uvicorn/worker were not restarted; they run the old code until restarted.
- A push that arrives while a scan is RUNNING coalesces into it; its commits are covered by the
  next push's scan (diff from the last scanned commit), not immediately. No follow-up scan is
  scheduled automatically.
- Playwright e2e not run.

## Operator setup

- `AISCP_PUBLIC_BASE_URL=https://<tunnel-host>` (origin only), then restart API and worker.
- GitHub PAT: classic needs `repo` + `workflow`; fine-grained needs Contents, Secrets and
  Workflows read/write.
- Existing repositories with a completed scan are not auto-installed retroactively; use
  "Set up push scans" on the repository page (or run another full scan).

## Self-Check: PASSED

Files exist (ci module, migration 0010, tests, frontend components) and all eight commits are in
`git log`.
