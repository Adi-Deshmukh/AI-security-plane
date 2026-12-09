# Phase 03 Plan 03: Hardened Git Acquisition (`aiscp/gitsource/`) Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`platform\scripts\backend-gates.ps1`: ruff, ruff format, mypy strict, alembic check, 701 passed pytest suite including 41 tests in `tests/unit/gitsource/`)

## What Was Built

1. **Clone Source Descriptors (`platform/backend/src/aiscp/gitsource/source.py`)**
   - `CloneSource.github(clone_url, token)`: Validates HTTPS GitHub clone URL via `validate_github_clone_url`, validates printable non-whitespace ASCII PAT (`InvalidTokenError` without echoing token), constructs isolated HTTP Basic `Authorization` header, and suppresses secrets from `__repr__`.
   - `CloneSource.local_fixture(bare_repo)`: Accepts only existing absolute directory paths for guarded test/E2E runs (`allow_file_protocol=True`, no credentials).

2. **Hardened Subprocess Runner (`platform/backend/src/aiscp/gitsource/runner.py`)**
   - `build_git_env`: Strict parent env allow-list (`PATH`, `SYSTEMROOT`, `WINDIR`, `TEMP`, `TMP`, `COMSPEC`, `LANG`, `LC_*`), isolated `HOME`/`USERPROFILE`/`XDG_CONFIG_HOME`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=os.devnull`, `GIT_TERMINAL_PROMPT=0`, `GIT_LFS_SKIP_SMUDGE=1`, and `GIT_CONFIG_*` pairs enforcing empty `core.hooksPath`, `protocol.allow=never`, `protocol.https.allow=always`, empty `credential.helper`, disabled fsmonitor/submodules, optional `protocol.file.allow=always` (fixture only), and `http.extraHeader`.
   - `GitRunner.run`: Uses `subprocess.Popen` (`shell=False`), logs subcommand name only (skipping `-c`/`-C` option values), kills spawned process tree on timeout (`taskkill /T /F /PID` on Windows, `os.killpg` on POSIX), maps stderr to typed `GitErrorCode` (`git_auth`, `git_not_found`, `commit_not_found`, `git_timeout`, `git_failed`, `repo_too_large`), and caps/redacts stderr detail via `redact_git_output`.

3. **Workspace & Object-Store Acquisition (`workspace.py`, `acquire.py`)**
   - `Workspace.create`: Enforces non-OneDrive path and removes read-only pack files on exit via `shutil.rmtree(..., onexc=...)`.
   - `LocalRepository`, `resolve_branch_head`, `validate_branch_name`, `validate_sha`: Implements branch-head resolution, pinned-SHA depth-1 full fetches, `--filter=blob:none` incremental fetches with automatic fallback (`partial_clone=False`) when filters are rejected, strict `ls-tree -r -z` mode preservation (`100644`, `120000` symlink, `160000` gitlink), `--no-renames --name-status -z` diffing (raising `GitCommandError` rather than swallowing failures), strict `cat-file --batch-check`/`--batch` framing without working-tree checkout, and `count-objects -v` size reporting.
   - Verified over local bare repos (`file://` transport respects `uploadpack.allowFilter` and `uploadpack.allowAnySHA1InWant`; depth-limited fetches behave identically via `file://` remote URI).

4. **PAT Isolation & Security Proofs (`tests/unit/gitsource/test_pat_isolation.py`)**
   - Verified via `subprocess.Popen` spy, workspace filesystem scan, `git config --list --show-origin`, error attributes, and captured `stderr` structlog output that canary PATs and base64 blobs never reach argv, disk, config, logs, or exceptions.
