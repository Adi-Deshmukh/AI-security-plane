---
phase: 01-application-foundation
plan: 09
subsystem: frontend
tags: [nextjs, settings, write-only-secrets, tanstack-query, base-ui, tdd]
requires:
  - phase: 01-07
    provides: /api/v1/settings write-only API (overview, credentials, ai-provider, scanning)
  - phase: 01-08
    provides: Next.js shell, typed openapi-fetch client with CSRF, shadcn components, gates
provides:
  - /settings page (GitHub token, AI provider, scanning preferences) with write-only secret inputs
  - dashboard Configuration card (first), System health, repositories empty state
  - settings TanStack Query hooks sharing the ["settings"] key
affects: [01-10]
tech-stack:
  added: []
  patterns: [uncontrolled secret inputs read-and-cleared on submit, one-shot secret wrapper as mutation variables, mutation gcTime 0, in-memory fake settings API for component tests]
key-files:
  created:
    - platform/frontend/src/lib/api/settings.ts
    - platform/frontend/src/app/(app)/settings/page.tsx
    - platform/frontend/src/components/settings/{settings-view,credential-section,ai-provider-section,scanning-section,secret-field,form-bits,validation,options,status-badge}.tsx|ts
    - platform/frontend/src/components/dashboard/{configuration-card,repositories-empty}.tsx
    - platform/frontend/src/components/settings/*.test.tsx, platform/frontend/src/components/dashboard/*.test.tsx
  modified:
    - platform/frontend/src/app/(app)/page.tsx
    - platform/frontend/src/components/health-card.tsx
key-decisions:
  - "Secret inputs are uncontrolled and read-and-cleared at submit (after client validation), not only after success; a failed save requires re-pasting"
  - "Mutation variables carry a one-shot secret wrapper, so TanStack's mutation cache never holds the value after the request body is built; secret mutations use gcTime 0"
  - "AI card is one form: provider/model/base URL plus optional key sent in a single PUT /settings/ai-provider; primary button stays 'Save AI settings'; toasts 'AI settings saved.' + ' AI API key saved.'/' AI API key replaced.'"
  - "Dashboard AI row is Configured only when a provider config AND a decryptable key exist"
metrics:
  duration: ~45 min
  completed: 2026-12-08
  tasks: 2 of 2
  tests: 83 passing (14 files), up from 49
---

# Phase 1 Plan 09: Settings page and dashboard completion Summary

Write-only Settings page (GitHub token, AI provider with optional key, scanning preferences) and a finished Dashboard (Configuration card first, System health, honest repositories empty state), all driven only by `GET /api/v1/settings` metadata. No secret value is ever pre-filled, rendered, cached or toasted.

## Tasks

| Task | Name | Commits |
|------|------|---------|
| 1 | Regenerate types, settings hooks, dashboard completion | ad327a5 (RED tests), 438e714 (GREEN) |
| 2 | Settings page: credentials, AI provider, scanning | ff3d890 (RED tests), 1c4bb7b (GREEN) |

## Verification (actual results)
- `npm run gen:api` (after sourcing dev-env): succeeded; `openapi.json` and `schema.d.ts` were already current (01-08 regenerated after 01-07), so there was no diff to commit. `schema.d.ts` contains `/api/v1/settings`, `/settings/ai-provider`, `/settings/credentials/{kind}`, `/settings/scanning`.
- RED: both test commits failed on missing modules before implementation.
- `npx vitest run src/components/dashboard`: 7/7 pass. `npx vitest run src/components/settings`: 26/26 pass.
- `bash platform/scripts/frontend-gates.sh`: exit 0 (eslint 0 problems, `tsc --noEmit` clean, vitest 83/83 across 14 files, no `font-medium` in `src`).
- `npm run build`: exit 0; `/settings` now in the route list (static shell, data loaded client-side).
- Component-level canary (`settings-page.test.tsx`): after saving a GitHub token and an AI key, neither value appears in `document.body.innerHTML`, the query cache, any mutation state, `localStorage`, `sessionStorage` or toast calls; every password input is empty; spent one-shot secrets return "".
- Backend untouched, so backend gates were not re-run.
- NOT verified: real browser against a live backend (plan 10 Playwright DOM canary), visual review in light/dark themes.

## Deviations from Plan

**1. [Rule 2 - Accessibility/spec] Card titles rendered as `<h2>`.** shadcn `CardTitle` is a `div`; UI-SPEC requires h2 section/card titles. `HealthCard` (01-08) now wraps its title in an `<h2>` too, so the dashboard order test can check heading order. Files: `health-card.tsx`.

**2. [Interpretation] AI key button label.** Amendment 1 says configured credentials show "Replace key". UI-SPEC also says the AI card has one primary "Save AI settings" that saves config and, if non-blank, the key, with the 400 partial-failure path. These conflict for the AI card. The plan's tests need the partial-failure path, so I kept one form with "Save AI settings". Amendment 1 shows up in the key placeholder ("Leave blank to keep the current key") and in the toast ("AI settings saved. AI API key replaced."). The GitHub card uses "Save token"/"Replace token" exactly. "Remove key" works as specified via an alert-dialog.

**3. [Added copy] Blank secret submit.** Submitting a blank GitHub token sends nothing (per the plan) and shows the field message "Paste a token to save it." (or "Paste a new token to replace it."). Without it the button would appear to do nothing. This copy is not in UI-SPEC.

**4. [Added copy] 409 conflict** maps to "Couldn't save because another save happened at the same time. Try again." (01-07 says 409 means retry).

**5. Secret inputs clear at submit, not after success.** This is stricter than "cleared after save" (T-01-45). It means a failed save (422/400/network) requires re-pasting.

**6. Generated types unchanged.** The plan said to commit regenerated `openapi.json`/`schema.d.ts`. They were already current, so nothing was committed.

No packages were installed. react-hook-form/zod were not needed (plain React state + small validators).

## Requirements
UI-02 and UI-03 are marked complete. SET-04 and SET-06 were already complete. SET-05 is left **Partial/unchecked** on purpose. Its browser-DOM half is covered only by component-level tests so far, and plan 10's Playwright DOM canary is the real check.

## Known Stubs
None. The repositories empty state intentionally has no CTA (Phase 2 delivers repository connection). Phase references were checked against ROADMAP (Phase 2 repositories, Phase 3 scanning).

## Threat Flags
None. No new network surface; all calls go through the existing same-origin client with CSRF header (T-01-48). T-01-45 mitigated as described; T-01-46/47 accepted per plan.

## Self-Check: PASSED
Files exist (settings.ts, settings page, 9 settings modules, 2 dashboard components, 6 test files); commits ad327a5, 438e714, ff3d890, 1c4bb7b present in `git log`.
