---
phase: 01-application-foundation
plan: 08
subsystem: frontend
tags: [nextjs, shadcn, base-ui, tailwind, openapi-fetch, vitest, tanstack-query]
requires:
  - phase: 01-05
    provides: auth and health API under /api/v1, export-openapi CLI
provides:
  - platform/frontend Next.js 16.5 shell (login, sidebar layout, dashboard health card, placeholders)
  - typed openapi-fetch client with CSRF header and 401 handling
  - frontend gates (eslint, tsc, vitest, font-medium grep)
affects: [01-09, 01-10]
tech-stack:
  added: [next 16.5.1, react 19.3.1, tailwindcss 4.3.3, "@tailwindcss/turbopack", "@base-ui/react", "@tanstack/react-query", openapi-fetch, openapi-typescript, lucide-react, sonner, next-themes, vitest 5, testing-library, jsdom]
  patterns: [same-origin /api rewrite, presence-only proxy.ts, in-memory CSRF token, shadcn vendored components]
key-files:
  created:
    - platform/frontend/** (see git)
    - platform/scripts/frontend-gates.sh
    - platform/scripts/frontend-gates.ps1
metrics:
  completed: 2026-12-08
  tasks: 3 of 3
  tests: 49 passing (8 files)
---

# Phase 1 Plan 08: Next.js frontend shell Summary

Next.js 16.5 App Router shell on shadcn/Base UI (neutral theme): same-origin `/api` rewrite to FastAPI, cookie-presence redirect in `proxy.ts`, typed openapi-fetch client with CSRF and 401 handling, login page, sidebar layout, a dashboard with real backend health, three honest placeholder pages and one-command gates.

## Tasks

| Task | Name | Status | Commit |
|------|------|--------|--------|
| 1 | Package legitimacy check | Approved by operator (list reviewed, replied "approved") | n/a |
| 2 | Scaffold, shadcn, rewrite, proxy, typed client, gates | Done | 0450c4a |
| 3 | Login, sidebar shell, health dashboard, placeholders | Done | 9a418ab |

## Verification (actual results)
- `bash platform/scripts/frontend-gates.sh`: exit 0 (eslint clean, `tsc --noEmit` clean, vitest 49/49 passed, no `font-medium` in `src`).
- `npm run build`: exit 0 (routes `/`, `/login`, `/findings`, `/pipelines`, `/repositories`; `Proxy` active).
- `grep '"typescript": "~6.0.3"' package.json`: present. No `access-control-allow-origin` anywhere in `src` or `next.config.ts`.
- Smoke test against `next start` (backend NOT running): `/` and `/settings` without cookie return 307 to `/login` (with `?next=`); `/login` with cookie returns 307 to `/`; `/findings` with cookie 200; responses carry `X-Frame-Options: DENY` and `frame-ancestors 'none'`, no `X-Powered-By`.
- NOT verified: a real browser login against the running backend (plan 10 Playwright), and `/api` proxying to a live backend (backend was down; the rewrite returned a proxy 500, which is expected). `gen:api` was run against the real backend OpenAPI export and succeeded.

## Decisions
- shadcn `base-nova` preset (Base UI, neutral, CSS variables); `-p base-nova` is not a valid preset name in 4.24.1, `-d` (defaults) produces it.
- Vendored `shadcn/tailwind.css` into `src/app/shadcn-tailwind.css` and replaced the CLI-added `cn` package with `clsx` + `tailwind-merge` in `src/lib/utils.ts`, so neither `shadcn` nor `cn` is a dependency (neither was on the approved list).
- Log out is a ghost button in the sidebar footer (per UI-SPEC), not a dropdown menu item as the plan prose says. Behavior (POST with X-CSRF-Token, clear cache, go to /login) is tested.
- Health "Database & migrations" shows a neutral `Unknown` badge when the request itself fails (API unreachable); `Not ready` only when the backend returned 503.
- `openapi-fetch` client resolves `fetch` at call time (`fetch: (r) => globalThis.fetch(r)`) so tests and instrumentation can replace it.
- `proxy.ts` has no `matcher`; `decideRedirect` filters `/api/`, `/_next/` and static files (a hand-written matcher regex silently excluded every non-root path).

## Deviations from Plan

**1. [Package scope] `@tailwindcss/turbopack` instead of `@tailwindcss/postcss`.**
`create-next-app@16.5.1` scaffolds Tailwind 4.3.3 via `@tailwindcss/turbopack` (same Tailwind Labs maintainers; Next docs prescribe it for Turbopack) with a `turbopack.rules` entry. The approved list named `@tailwindcss/postcss`; the turbopack loader replaces it and `@tailwindcss/postcss` is not installed. Operator should be aware of this substitution.

**2. [Rule 3 - Blocking] shadcn CLI added `cn` and `shadcn` as dependencies.** Not on the approved list. Removed both (see Decisions). Note `npx shadcn add` re-adds `cn` each run; re-remove it and re-point imports to `@/lib/utils` when adding components in plan 09.

**3. [Rule 3 - Blocking] `openapi-typescript@7.13` peer range is `typescript ^5`.** Added `overrides: { "openapi-typescript": { "typescript": "$typescript" } }` in package.json so TS stays at ~6.0.3 without `--legacy-peer-deps`.

**4. [Rule 1 - Bug] Generated `use-mobile.ts` failed the Next 16 lint rule (`set-state-in-effect`).** Rewrote it with `useSyncExternalStore`.

**5. [Rule 1 - Bug] Overwrote scaffold `next.config.ts` and lost the Tailwind Turbopack loader rule**, so CSS was not processed; restored the rule and pinned `turbopack.root` (a stray `package-lock.json` in the user's home directory was changing the inferred root). Fixed in 9a418ab.

**6. [Rule 1 - Bug] Generated shadcn defaults vs UI-SPEC:** `font-medium` replaced (semibold/normal), input made 36px/14px, sidebar width 15rem, dark `--sidebar-primary` blue replaced with neutral, `--font-sans` self-reference fixed, status and severity tokens added, reduced-motion CSS added, `warning` alert variant added.

**7.** The generated page `src/app/page.tsx`, README.md, AGENTS.md and sample SVGs were removed.

## Known Stubs / honest gaps
- `/settings` is linked from the sidebar but the page does not exist until plan 09 (currently 404).
- Dashboard has only the System health card; the Configuration card and repositories empty state are plan 09 (internal comments only, nothing fake rendered).

## QUICKREF notes (for the orchestrator to merge)
- Frontend root `platform/frontend`; gate: `bash platform/scripts/frontend-gates.sh` (or `.ps1`). Regenerate API types: `source platform/scripts/dev-env.sh` then `npm run gen:api` in `platform/frontend` (commit `src/lib/api/openapi.json` and `schema.d.ts`).
- `src/lib/api/client.ts`: `api` (openapi-fetch), `unwrap(promise)` throws `ApiError` (`src/lib/api/problem.ts`: `status`, `problem`, `requestId`, `retryAfterSeconds`); 401 handler clears `queryClient` and CSRF token then `hardRedirect("/login?next=...")` (`src/lib/navigation.ts`, mock this in tests).
- `src/lib/auth.ts`: `SESSION_COOKIE_NAME`, `setCsrfToken/getCsrfToken` (memory only). `src/lib/safe-next.ts` `safeNextPath`.
- Test helpers: `src/test-utils.tsx` (`jsonResponse`, `problemResponse`, `renderWithClient`); stub fetch with `vi.stubGlobal("fetch", ...)`; `matchMedia` is polyfilled in `vitest.setup.ts`.
- UI building blocks: `StatusBadge` (ok/warning/neutral/error), `QueryError` ("Retry loading" + request id), `PageHeader`, `Alert variant="warning"`.
- After `npx shadcn add`: re-run `grep -rn font-medium src`, replace `from "cn"` with `@/lib/utils`, uninstall `cn`/`shadcn` if re-added.

## Self-Check: PASSED
Commits 0450c4a and 9a418ab exist; frontend gates and build verified as reported above.
