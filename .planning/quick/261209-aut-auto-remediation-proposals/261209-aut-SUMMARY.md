---
quick_id: 261209-aut
title: Automatically generate AI fix proposals after scans
date: 2026-12-09
status: complete
commits: [cb650d5, 2c7678a, bb86d72, 4e384b9, 79e373f, e27aebc, abae3d1]
---

# Quick Task 261209-aut Summary

**Completing a scan now automatically queues AI fix proposals for findings that are new or reopened in that scan, and the remediation worker generates them with no operator request; the manual "Propose fix" button is removed.**

## What changed

- **Backend (`2c7678a`):** `ScanWorker._fenced_finalize` runs `RemediationService.queue_auto_for_findings` in the scan-completion transaction, driven by `FindingHistory` rows for that scan (`to_status` open/reopened = new or reopened only). Bounded by the new `remediation_auto_max_per_scan` setting (default 25, severity-ordered). Silent skips: AI not configured (presence-only check, same as the API), repo not readable, denied path, active attempt, current attempt `proposed`/`accepted`, or per-finding attempt cap. Auto attempts have `requested_by=None` and an audit event with `trigger: scan_auto`. ADR 0008 gained §10.
- **Frontend (`4e384b9`):** empty state copy says proposals are generated automatically after each scan; the Propose button (and its handler) is removed. Regenerate/Accept/Dismiss unchanged; the Configure-AI alert + link remains when no provider is set.
- **E2E (`e27aebc`):** new `advance-remediation` fixture step adds `app/legacy.py`; the spec configures a loopback `openai_compatible` provider (127.0.0.1:9 — fail-fast locally, no real provider call), runs an incremental scan, and reviews the auto-generated proposal through Accept, with the finding still Open.

## Verification

- New backend tests: `tests/integration/worker/test_auto_remediation.py` (8 passed) — scan-completion queueing + worker proposal, no-AI skip, rescan no-duplicate, cap/order, reviewed/active/denied/capped skips.
- Affected suites: worker run/ai, remediations API, config — 93 passed combined after extending the shared worker conftest cleanup to remove committed `remediation.%` audit rows (auto-queueing during `test_worker_ai` scans otherwise polluted their global audit counts).
- Frontend: lint + typecheck clean; full Vitest suite 196 passed with `--maxWorkers=4` (the default 30-worker spawn timed out repeatedly under current machine load; same tests pass capped).
- Browser E2E: `bash platform/scripts/e2e.sh` exit 0 — scans-findings, remediation (auto proposal), auth-settings all pass. Dev servers on :8000/:3000 were stopped with operator approval so the script could own the ports.
- Backend gates: 1532 passed, 1 failed — `test_full_ruleset_scans_2000_adversarial_lines_within_file_budget` exceeds its per-file time budget under current local load. It passed in this morning's full gates run (04-09), fails standalone under load, and this diff touches no scanner code.

## Deviations

- The E2E initially disabled the `sast` category to keep the scan AI stage offline, but that also disables INJ-* rules, so no finding was produced. Replaced with a loopback openai-compatible provider whose connection fails fast locally; regex findings are still produced and kept when the AI stage cannot run.
- The E2E waits for the new scan's row id rather than the first completed incremental row, which belonged to the previous spec.
