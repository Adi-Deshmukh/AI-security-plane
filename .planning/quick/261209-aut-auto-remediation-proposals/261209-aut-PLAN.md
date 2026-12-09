---
quick_id: 261209-aut
title: Automatically generate AI fix proposals after scans
date: 2026-12-09
status: executing
---

# Quick Task 261209-aut: Automatically generate AI fix proposals after scans

## Request

AI Fix Proposal should be generated automatically instead of on operator request: when the
vulnerability scan finishes, the fix-proposal agent should run for the findings it produced.

## Locked decisions (operator, 2026-12-09)

1. **Scope:** only findings newly seen or reopened in the just-completed scan.
2. **Always on:** no enable toggle; the manual "Propose fix" button is removed from the empty
   state (Regenerate/Accept/Dismiss actions remain). Auto-generation still requires a configured
   AI provider + key and a readable repo token; otherwise it skips silently (logged count only).
3. **Cap:** at most 25 auto-queued proposals per scan (`remediation_auto_max_per_scan`, default
   25), ordered by severity (critical → info), then line, then id.

## Design

- In `ScanWorker._fenced_finalize`, inside the same transaction that completes the scan, after
  `ScanLifecycle.complete` reconciles findings: collect finding ids from `FindingHistory` rows
  for this scan with `to_status` in (`open`, `reopened`), order by severity rank desc/line/id,
  take the first `remediation_auto_max_per_scan`, and call
  `RemediationService.queue_auto(organization_id, finding_id, scan_id=...)` for each.
- `queue_auto` never raises for skip reasons; it inserts a `queued` attempt only when: finding
  exists in org, status open/reopened, repo `can_read`, AI provider+key present (presence only,
  no decryption — same rule as the API), no active attempt, attempts below
  `remediation_max_attempts_per_finding`, latest attempt is not `proposed`/`accepted` (never
  override an operator review/approval), and the file is not on `remediation_denied_paths`.
  Audit: `REMEDIATION_REQUESTED` with `actor_user_id=None`, metadata `trigger=scan_auto`,
  `scan_id`. Insert races (unique active index) collapse to a skip via savepoint.
- The remediation worker already alternates with scans in `run_loop`, so queued attempts are
  processed without further changes. The manual `request` API path stays for Regenerate.
- Frontend: empty state loses the Propose button; copy says proposals are generated
  automatically after each scan. Configure-AI alert + link stays when no provider is set.
- E2E: new fixture step `advance-remediation` adds `app/legacy.py` (SQL injection) after the
  scans spec has run; the remediation spec configures a dummy AI provider, disables the `sast`
  scanning category (so the scan AI stage does not call a real provider), advances the fixture,
  runs an incremental scan, and expects the proposal to appear with no button press.

## Acceptance criteria

- Completing a scan with AI configured queues attempts for new/reopened findings (and the
  remediation worker then proposes them); without AI configured, or on a rescan with nothing
  new/reopened, nothing is queued.
- Cap, denied-path, active-attempt, proposed/accepted-current and attempt-cap skips hold.
- Card empty state has no "Propose fix" button; honesty/no-anchor tests still pass.
- `backend-gates.sh`, `frontend-gates.sh`, `e2e.sh` all exit 0.

## Tasks

1. Backend: failing tests → `remediation_auto_max_per_scan` setting, `RemediationService.queue_auto`,
   scan-finalize hook, ADR 0008 note.
2. Frontend: failing card tests → remove Propose button + auto copy.
3. E2E: `advance-remediation` fixture step + spec rewrite + script wiring; full gates.
