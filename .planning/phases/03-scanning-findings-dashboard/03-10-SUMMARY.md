# Phase 03 Plan 10: Findings UI, URL Filters, Ignore Lifecycle & Dashboard Card Summary

**Status:** Complete  
**Verified:** 2026-12-08 (`platform\scripts\frontend-gates.ps1`: eslint, tsc, 25 files / 138 Vitest specs passed, zero `font-medium`; `package.json` & `package-lock.json` unchanged)

## What Was Built

1. **URL Filter Codec & Findings API Hooks (`platform/frontend/src/lib/findings-filters.ts`, `lib/api/findings.ts`)**
   - Implemented `parseFindingFilters`, `serializeFindingFilters`, and `toApiQuery` backed by canonical `SEVERITIES` and `FINDING_STATUSES` constants asserted against `schema.d.ts` (`satisfies`). Invalid UUIDs, unknown enum strings, non-positive integers, and unsafe characters are silently dropped.
   - Implemented `useFindings` (with `keepPreviousData`), `useFinding`, `useFindingsSummary`, `useIgnoreFinding`, and `useUnignoreFinding` (invalidating `FINDINGS_KEY` on settle).

2. **Findings Triage List & Detail Views (`platform/frontend/src/components/findings/`, `app/(app)/findings/`)**
   - Built `FindingsView`, `FindingsFiltersBar`, `SeverityBadge`, `FindingStatusBadge`, `IgnoreFindingDialog`, and `FindingDetailView` under `/findings` (wrapped in `<Suspense>` for Next 16) and `/findings/[id]`.
   - URL-driven filter state (`router.replace`), default `open` + `reopened` preselection when URL lacks `status`, dismissible `New in scan` chip, `aiscp-pattern-rules`-only scanner dropdown, distinct zero-findings vs restrictive-filter empty states, safe `<pre>` evidence rendering, `https://`-guarded `Open on GitHub` link, chronological status history (`Scanner` vs `You`), and human-only ignore (3–500 char reason) / unignore actions with DOM canary tests (`findings.test.tsx`, `finding-detail.test.tsx`).

3. **Dashboard Card, Navigation & Settings Naming (`platform/frontend/src/components/`)**
   - Added `FindingsCard` (`Open findings` with links to `/findings?severity=...&status=open&status=reopened` and zero-state before scans) to `app/(app)/page.tsx`.
   - Removed the `Soon` badge on `/findings` in `app-sidebar.tsx` and removed `PLACEHOLDERS.findings` from `placeholders.ts` (keeping `PLACEHOLDERS.pipelines`).
   - Updated Settings scanning category labels in `options.ts` and `scanning-section.tsx` from `"SAST"` to `"Code pattern rules"` and added `"(No dependency rules yet)"` helper text beside `"Dependencies"` without changing API keys (`"sast"`).
