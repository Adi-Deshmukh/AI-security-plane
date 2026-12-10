---
phase: quick-261210-ctm
plan: 01
type: execute
wave: 1
depends_on: []
files_modified:
  - platform/backend/src/aiscp/analytics/__init__.py
  - platform/backend/src/aiscp/analytics/schemas.py
  - platform/backend/src/aiscp/analytics/service.py
  - platform/backend/src/aiscp/analytics/breakdown.py
  - platform/backend/src/aiscp/analytics/router.py
  - platform/backend/src/aiscp/main.py
  - platform/backend/tests/integration/test_analytics_service.py
  - platform/backend/tests/api/test_analytics_api.py
  - platform/frontend/src/lib/api/openapi.json
  - platform/frontend/src/lib/api/schema.d.ts
  - platform/frontend/src/components/analytics/use-chart-width.ts
  - platform/frontend/src/components/analytics/chart-tooltip.tsx
  - platform/frontend/src/components/analytics/chart-table.tsx
  - platform/frontend/src/components/analytics/scales.ts
  - platform/frontend/src/components/analytics/diverging-bars.tsx
  - platform/frontend/src/components/analytics/calendar-heatmap.tsx
  - platform/frontend/src/components/analytics/matrix-heatmap.tsx
  - platform/frontend/src/components/analytics/top-rules.tsx
  - platform/frontend/src/components/analytics/dot-plot.tsx
  - platform/frontend/src/components/analytics/stacked-bar.tsx
  - platform/frontend/src/components/analytics/charts.test.tsx
  - platform/frontend/src/lib/api/analytics.ts
  - platform/frontend/src/components/analytics/format.ts
  - platform/frontend/src/components/analytics/fixtures.ts
  - platform/frontend/src/components/analytics/range-control.tsx
  - platform/frontend/src/components/analytics/metric-tiles.tsx
  - platform/frontend/src/components/analytics/summary-blocks.tsx
  - platform/frontend/src/components/analytics/analytics-view.tsx
  - platform/frontend/src/components/analytics/analytics.test.tsx
  - platform/frontend/src/app/(app)/analytics/page.tsx
  - platform/frontend/src/components/app-sidebar.tsx
  - platform/frontend/src/components/app-sidebar.test.tsx
  - docs/API_CONTRACTS.md
autonomous: true
requirements: [QUICK-261210-ctm]

must_haves:
  truths:
    - "GET /api/v1/analytics/overview?days=30|90|180 returns zero-filled UTC daily buckets, current and previous period totals, duration points, outcomes, hotspots, AI stats and remediation stats for the caller's organization only"
    - "Invalid days returns 422 problem+json; no session returns 401; the route-security walk covers the route"
    - "Empty database returns one zero row per day and median_duration_seconds null (never a fake 0)"
    - "User can open /analytics from the sidebar (between Findings and Pipelines) and switch 30/90/180 days; the choice lives in ?days="
    - "Each chart shows real API data, an honest empty state when the period has no scans, a skeleton while loading, and QueryError (no numbers) when the API fails"
    - "Every chart has a visually hidden data table and never encodes identity by colour alone"
  artifacts:
    - path: "platform/backend/src/aiscp/analytics/service.py"
      provides: "AnalyticsService.overview(scope, days, now) aggregation"
    - path: "platform/backend/src/aiscp/analytics/router.py"
      provides: "GET /analytics/overview via protected_router"
      contains: "response_model=AnalyticsOverviewOut"
    - path: "platform/frontend/src/lib/api/analytics.ts"
      provides: "useAnalyticsOverview(days) TanStack Query hook"
    - path: "platform/frontend/src/app/(app)/analytics/page.tsx"
      provides: "/analytics route"
    - path: "docs/API_CONTRACTS.md"
      provides: "Analytics endpoint contract marked Implemented"
  key_links:
    - from: "platform/backend/src/aiscp/main.py"
      to: "aiscp.analytics.router"
      via: "app.include_router(analytics_router, prefix=API_PREFIX)"
      pattern: "analytics_router"
    - from: "platform/frontend/src/lib/api/analytics.ts"
      to: "/api/v1/analytics/overview"
      via: "api.GET with params.query.days"
      pattern: "analytics/overview"
    - from: "platform/frontend/src/components/app-sidebar.tsx"
      to: "/analytics"
      via: "MAIN_NAV entry with ChartColumn icon"
      pattern: "/analytics"
---

<objective>
Add an Analytics page that shows what the scanner has done over 30/90/180 days, backed by one read-only aggregate endpoint.

Purpose: The user wants graphs, heatmaps and metrics tracking scanner activity and output. Every figure must come from real persisted data (CLAUDE.md honesty rule).
Output: backend `aiscp.analytics` module + tests, regenerated API types, hand-written SVG chart components, `/analytics` page, sidebar entry, `docs/API_CONTRACTS.md`.

Data availability audit (done during planning, all charts are kept):
- Scans table has status, mode/requested_mode, started_at/finished_at, new/fixed/reopened/error/files_scanned counts, ai_status and ai_summary JSONB (files_analyzed, findings_reported, findings_rejected, hints_confirmed, hints_rejected). Everything for tiles, daily, heatmap, durations, outcomes and AI exists.
- Findings table has severity, status, rule_id, rule_name, repository_id. Hotspots exist.
- `remediations.checks` JSONB holds per-check results passed/failed/not_applicable (`aiscp.remediation.codes.CheckResult`) and `remediation_pull_requests` has status open/merged/closed, created_at, merged_at. The remediation block is kept.
- Nothing is dropped. One honesty caveat: remediation verdicts come from static checks (patch guards, originating rule, new-findings re-scan). `VALIDATION_NOTICE` in remediation/codes.py says no sandbox or runtime validation ran, so the UI must call them "static check verdicts", not sandbox validation.
- Hotspots show the current state (open now) and do not depend on the range. The section subtitle must say so.
</objective>

<execution_context>
@$HOME/.claude/get-shit-done/workflows/execute-plan.md
@$HOME/.claude/get-shit-done/templates/summary.md
</execution_context>

<context>
@.planning/STATE.md
@./CLAUDE.md
@platform/frontend/DESIGN.md

Branch: `feat/analytics` (already checked out). All commits stay on it. Do not push.

<interfaces>
Backend (extracted from the codebase; do not re-explore):

- Router pattern: `platform/backend/src/aiscp/findings/router.py` lines 1-66. `router = protected_router(prefix="/findings", tags=["findings"])` from `aiscp.core.routing`. Handlers are plain `def` with `db: DbSession` (`aiscp.core.db`) and `scope: CurrentScope` (`aiscp.identity.dependencies`, `Scope.organization_id: uuid.UUID`). Every route has `response_model=`. CSRF applies only to mutating routes, so a GET needs nothing extra. Register in `aiscp/main.py` next to `app.include_router(findings_router, prefix=API_PREFIX)` (line ~91).
- Service pattern: `FindingService(db).summary(scope)` in `findings/service.py` lines 152-185. It uses `select(...).where(X.organization_id == scope.organization_id).group_by(...)` and zero-fills dicts from the enums.
- `aiscp.scans.models`: `Scan` columns are organization_id, repository_id, requested_mode, mode (nullable), status, started_at, finished_at, failure_code, cancel_requested_at, findings_count, critical..info_count, new_count, fixed_count, reopened_count, removed_count, files_scanned, files_skipped, error_count (all nullable ints), ai_status (nullable text), ai_summary (JSONB). `ScanState` is pending/running/completed/failed/cancelled. `ScanMode` is full/incremental. Check constraints you must satisfy when seeding: failed implies failure_code set; terminal status implies finished_at set; findings_count only when completed; cancelled implies cancel_requested_at set and failure_code null.
- `aiscp.ai.types.AiStatus` is ran, partial, not_configured, key_undecryptable, auth_failed, not_requested, none_analyzed, config_invalid, plus any others in the enum. `AiScanSummary.to_json()` keys: files_analyzed, files_skipped, files_failed, findings_reported, findings_rejected, hints_confirmed, hints_rejected, hints_unanswered.
- `aiscp.findings.models`: `Severity` is critical/high/medium/low/info. `FindingStatus` is open/fixed/reopened/removed/ignored. `Finding` has repository_id, rule_id, rule_name, severity, status. `findings/service.py` has `_LIVE_STATUSES` (open + reopened). Reuse it or define the same tuple.
- `aiscp.repositories.models.Repository.full_name: str`.
- `aiscp.remediation.models.Remediation` (table remediations, CreatedAtMixin so it has `created_at`) has organization_id, `checks` JSONB of shape `{"checks": [{"name", "result", ...}], ...}`. `aiscp.remediation.schemas.parse_checks(raw)` returns a parsed object with `.checks[*].result` in {"passed","failed","not_applicable"}, or None.
- `aiscp.remediation.pr_models.RemediationPullRequest` (TimestampMixin so it has `created_at`) has organization_id (confirm with grep), status open/merged/closed, merged_at.
- Test fixtures: `tests/fixtures_db.py` provides `db_session` (transaction-per-test, savepoints) and `default_org_id`. `tests/api/conftest.py` provides `client`, `admin`, `logged_in_client`, and `make_client(app)`. Seed helpers to copy: `_seed_repo` and `_nf` in `tests/api/test_findings_api.py` lines 28-70. `tests/api/test_route_security.py` walks app routes and asserts 401 for everything not in `PUBLIC`, so a new protected route is covered automatically.
- OpenAPI regen: `npm run gen:api` (from platform/frontend) runs `scripts/gen-api.mjs`, which calls `uv run aiscp export-openapi --out src/lib/api/openapi.json` and then openapi-typescript. It needs no running server.

Frontend:
- Nav: `src/components/app-sidebar.tsx` has `MAIN_NAV: NavItem[]` (line 44, items `{ href, label, icon, soon? }`, Findings at line 47, Pipelines at line 48). `PAGE_TITLES` is derived from MAIN_NAV automatically.
- Page pattern: `src/app/(app)/findings/page.tsx` wraps a client view in `<Suspense fallback={Skeleton...}>` because the view uses `useSearchParams`. URL sync: `findings-view.tsx` uses `useRouter().replace(...)` and `useSearchParams()`.
- Segmented pressed buttons: `src/components/findings/findings-filters-bar.tsx` around lines 150-190 (`aria-pressed={active}`). Severity dot classes: `bg-severity-{critical|high|medium|low|info}` (see `components/findings/severity.tsx`, `SEVERITY_META`).
- `PageHeader({ title, description })` in `components/page-header.tsx`. `QueryError({ what, error, onRetry })` in `components/query-error.tsx`. `Card` is in `components/ui/card.tsx` and `Skeleton` in `components/ui/skeleton.tsx`.
- Hook pattern: `src/lib/api/findings.ts` lines 19-38 uses `useQuery({ queryKey, queryFn: () => unwrap(api.GET("/api/v1/...", { params: { query } })), placeholderData: keepPreviousData })`, `Schemas[...]` type aliases, and `unwrap` (same imports as findings.ts).
- Tests: `src/test-utils.tsx` exports `jsonResponse`, `problemResponse`, `renderWithClient`. Mocking pattern: `components/findings/findings.test.tsx` (does `vi.mock("next/navigation", ...)` at line 13; copy its fetch-mocking approach) and `components/findings/test-api.ts`. `vitest.setup.ts` has no ResizeObserver polyfill.
- Colour tokens (globals.css): `status-ok`, `status-error`, `status-warning`, `status-neutral`, `muted`, `border`, `foreground`, `background`, `muted-foreground`. Sequential ramp `chart-1` (ink, strongest) to `chart-5` (lightest). In `.dark` the ramp is reversed (chart-1 = #ecebe8), so "more = chart-1" stays highest-contrast in both themes.
</interfaces>
</context>

<tasks>

<task type="auto" tdd="true">
  <name>Task 1: Backend analytics module, endpoint, tests and API type regeneration</name>
  <files>platform/backend/src/aiscp/analytics/__init__.py, platform/backend/src/aiscp/analytics/schemas.py, platform/backend/src/aiscp/analytics/service.py, platform/backend/src/aiscp/analytics/breakdown.py, platform/backend/src/aiscp/analytics/router.py, platform/backend/src/aiscp/main.py, platform/backend/tests/integration/test_analytics_service.py, platform/backend/tests/api/test_analytics_api.py, platform/frontend/src/lib/api/openapi.json, platform/frontend/src/lib/api/schema.d.ts</files>
  <behavior>
    - Empty DB, days=90: `daily` has exactly 90 rows (one per UTC date, ascending, last = today UTC), all counts 0. totals.current and totals.previous are all 0 with median_duration_seconds null. duration_points=[], outcomes all 0, hotspots empty, ai sums 0, remediation all 0.
    - Seeded completed scan finished today 23:30 UTC with new=3, fixed=2, reopened=1, files_scanned=40 lands in today's bucket (scans=1,new=3,fixed=2,reopened=1). One finished yesterday 00:10 UTC lands in yesterday's bucket.
    - Scan finished 100 days ago (days=90) counts only in totals.previous. Scan finished 200 days ago counts in neither.
    - Median: completed durations 10s, 20s, 60s give 20.0. Failed and cancelled scans are excluded from the median.
    - Outcomes: completed with error_count 0 and ai_status ran gives completed. Completed with error_count>0 gives completed_with_errors. Completed with a degraded ai_status gives completed_with_errors. Failed and cancelled map to their own buckets. Pending and running are not counted.
    - Hotspots: open + reopened findings only (fixed/ignored/removed excluded), grouped per repository x severity with zero-filled severities. top_rules is ordered by count desc then rule_id, capped at 10.
    - Tenant isolation: scans and findings in another organization never appear.
    - Remediation: proposal with any failed check gives failed. No failed and at least one passed gives passed. All not_applicable gives not_applicable. checks null is not counted. PRs created in range count as opened. merged_at in range counts as merged.
    - API: `?days=45` and `?days=abc` give 422 problem+json. No session gives 401. Default (no param) gives range.days=90.
  </behavior>
  <action>
Create the `aiscp.analytics` module (each file under 250 lines). Logic lives in the service, and the router stays thin per CLAUDE.md.

schemas.py: Pydantic v2 response models with explicit types.
- `RangeOut{days:int, start:datetime, end:datetime}`.
- `PeriodTotalsOut{scans_completed:int, scans_failed:int, findings_new:int, findings_fixed:int, files_scanned:int, median_duration_seconds: float|None}`.
- `TotalsOut{current:PeriodTotalsOut, previous:PeriodTotalsOut}`.
- `DailyBucketOut{date:datetime.date, scans:int, new:int, fixed:int, reopened:int}`.
- `DurationPointOut{finished_at:datetime, duration_seconds:float, mode:Literal["full","incremental"], repository_full_name:str}`.
- `OutcomesOut{completed, completed_with_errors, failed, cancelled: int}`.
- `HotspotRowOut{repository_id:UUID, repository_full_name:str, critical, high, medium, low, info, total:int}`.
- `TopRuleOut{rule_id, rule_name:str, count:int}`.
- `HotspotsOut{rows:list[HotspotRowOut], top_rules:list[TopRuleOut]}`.
- `AiStatsOut{files_analyzed, findings_reported, findings_rejected, hints_confirmed, hints_rejected, scans_without_ai: int}`.
- `RemediationStatsOut{passed, failed, not_applicable, prs_opened, prs_merged: int}`.
- `AnalyticsOverviewOut{range, totals, daily, duration_points, outcomes, hotspots, ai, remediation}`.

service.py: `class AnalyticsService` with `__init__(self, session: Session)` and `overview(self, scope: Scope, days: int, now: datetime) -> AnalyticsOverviewOut`. `now` is injected so tests are deterministic, and the router passes `datetime.now(UTC)`. Every query filters `organization_id == scope.organization_id`. This is the single tenant-filter point.
- Range: `today = now.astimezone(UTC).date()`, `start = datetime.combine(today - timedelta(days=days-1), time.min, UTC)`, `end = now`. Previous period is `[start - timedelta(days=days), start)`.
- Period totals come from one GROUP BY-style query per period over terminal scans with `finished_at` in the window:
  - `scans_completed`: count where status completed.
  - `scans_failed`: count where status failed.
  - `findings_new` / `findings_fixed` / `files_scanned`: `coalesce(sum(...),0)` over completed scans.
  - `median_duration_seconds`: `func.percentile_cont(0.5).within_group(extract('epoch', finished_at - started_at))` over completed scans with started_at not null. Return None when there are no rows. Never return 0 as a stand-in.
- Daily: group by `cast(func.timezone('UTC', Scan.finished_at), Date)`. scans = count of terminal scans (completed, failed, cancelled). new/fixed/reopened = coalesce-summed over completed scans only (use `case`). Zero-fill in Python for every date from start.date() to today.
- Duration points: completed scans with started_at in range, joined to Repository for full_name, mode = `coalesce(mode, requested_mode)`. Take the 500 most recent by finished_at desc, then return them ascending.
- Outcomes: completed_with_errors = completed AND (`coalesce(error_count,0) > 0` OR ai_status in the degraded set). Define the degraded set as a module constant that mirrors `AI_DEGRADED_STATUSES` in `platform/frontend/src/lib/api/scans.ts` (read lines 20-37 there). Before defining it, grep `platform/backend/src/aiscp/ai/` for an existing backend constant and reuse it if one exists.

breakdown.py: plain functions taking `(session, scope, start, end)`.
- `hotspots`: live findings grouped by repository_id, Repository.full_name and severity. Pivot to rows zero-filled from the `Severity` enum. Sort by total desc then full_name, capped at 20 rows. Top rules: group by rule_id, rule_name over live findings, ordered by count desc then rule_id, limit 10.
- `ai_stats`: sum `(Scan.ai_summary[key].astext).cast(Integer)` with coalesce for each of the five keys over completed scans in range. `scans_without_ai` = completed scans in range where ai_status is null or not in (ran, partial).
- `remediation_stats`: load `Remediation.checks` for rows with `created_at` in range and checks not null. Roll up each row in Python with `parse_checks`: any failed gives failed, else any passed gives passed, else not_applicable; skip rows that parse to None or have no checks. PR counts: `RemediationPullRequest` created_at in range gives opened, merged_at in range gives merged.
- The service composes these.

router.py: `router = protected_router(prefix="/analytics", tags=["analytics"])` and `@router.get("/overview", response_model=AnalyticsOverviewOut)` with `def get_overview(db: DbSession, scope: CurrentScope, days: Annotated[Literal[30, 90, 180], Query()] = 90)`. If FastAPI does not coerce the query string "30" to `Literal[30]` (check this with the 200 test), switch to `days: int = 90` plus an explicit check that raises the same RequestValidationError-shaped 422 the app already returns. Do not use a 400.

main.py: import and `app.include_router(analytics_router, prefix=API_PREFIX)` after findings.

Tests (write them first; they must fail before implementation):
- tests/integration/test_analytics_service.py calls the service directly with `db_session`, a fixed `now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)`, and a `Scope` for `default_org_id`. Build Scope the way other integration tests do; grep for `Scope(`. It covers every behavior bullet except the API ones.
- Seed Scan rows directly while satisfying the check constraints listed in interfaces. Seed Findings with a small local helper modeled on `_nf`/`_seed_repo`, or construct `Finding` with all NOT NULL columns.
- For remediations and PRs, reuse whatever seed helper exists in `tests/integration/test_remediation_flow.py` or `tests/api/test_remediation_pull_requests_api.py`; grep for `def _seed`. Add a second Organization to prove isolation.
- tests/api/test_analytics_api.py covers: logged_in_client GET with default params gives 200 with range.days==90 and len(daily)==90; days=30 gives 200 with 30 rows; days=45 and days=abc give 422 with content-type application/problem+json; an anonymous `client` gets 401.
- Run the existing test_route_security.py unchanged to confirm the walk covers the new route.

Then regenerate types: from platform/frontend run `npm run gen:api`. Commit the resulting openapi.json and schema.d.ts diffs, which should only add analytics paths and schemas. Inspect `git diff --stat` for unexpected churn.
  </action>
  <verify>
    <automated>cd platform/backend && uv run pytest tests/integration/test_analytics_service.py tests/api/test_analytics_api.py tests/api/test_route_security.py -q && uv run pytest -q && uv run ruff check . && uv run ruff format --check . && uv run mypy</automated>
  </verify>
  <done>All new tests pass along with the full backend suite. ruff and mypy are clean. openapi.json and schema.d.ts contain `/api/v1/analytics/overview` and `AnalyticsOverviewOut`. Commit `feat(261210-ctm): analytics overview aggregate endpoint` on feat/analytics.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: Hand-written SVG chart components with accessibility tables</name>
  <files>platform/frontend/src/components/analytics/use-chart-width.ts, platform/frontend/src/components/analytics/chart-tooltip.tsx, platform/frontend/src/components/analytics/chart-table.tsx, platform/frontend/src/components/analytics/scales.ts, platform/frontend/src/components/analytics/diverging-bars.tsx, platform/frontend/src/components/analytics/calendar-heatmap.tsx, platform/frontend/src/components/analytics/matrix-heatmap.tsx, platform/frontend/src/components/analytics/top-rules.tsx, platform/frontend/src/components/analytics/dot-plot.tsx, platform/frontend/src/components/analytics/stacked-bar.tsx, platform/frontend/src/components/analytics/charts.test.tsx</files>
  <behavior>
    - CalendarHeatmap given 90 daily rows renders 90 day cells, each with aria-label like "3 scans on 4 Dec" ("1 scan" singular, "No scans on 5 Dec" for zero). Zero cells use the muted class and the max-count cell uses the chart-1 class.
    - MatrixHeatmap renders one row per repository and 5 severity columns, with severity labels in column headers next to the dot. Non-zero cells print the count in mono, zero cells print nothing, and every cell has an aria-label like "acme/api: 2 high".
    - DivergingBars renders a hidden table with columns Date / New / Fixed / Reopened whose row count equals the input length. Hovering a bar group shows a tooltip with the formatted UTC date and three labelled values.
    - StackedBar legend shows each label with its count. Zero-count segments are not drawn but stay in the legend with 0.
    - DotPlot draws filled circles for full scans and unfilled rings for incremental scans, plus a dashed median line labelled "median {formatted}". With median null it draws no line.
    - useChartWidth returns a fallback width (640) when ResizeObserver is undefined (jsdom), so charts render in tests.
  </behavior>
  <action>
Build small presentational components in `src/components/analytics/`. Each file stays under 250 lines. Add no charting dependency: hand-written SVG keeps the bundle small and gives full control over the DESIGN.md marks; d3-scale/recharts would add weight for maybe 30 lines of scale math. The only non-presentational code is the hook and the scales.

- use-chart-width.ts: `useChartWidth<T extends HTMLElement>()` returns `[ref, width]`. It observes contentRect.width with ResizeObserver when defined, otherwise falls back to 640, and disconnects on unmount.
- scales.ts: pure helpers.
  - `linearScale(domain:[number,number], range:[number,number])`.
  - `niceMax(n)`.
  - `rampStep(count, max)` returns 0..4, where 0 means count==0 and otherwise `ceil(count/max*4)`.
  - `RAMP_CLASSES = ["fill-muted", "fill-chart-4", "fill-chart-3", "fill-chart-2", "fill-chart-1"]` plus matching `bg-*` variants for HTML cells.
  - `rampTextClass(step)` returns `text-background` for steps 3-4 and `text-foreground` otherwise, so mono counts stay legible. In .dark the ramp inverts, so check this still reads and adjust if not.
  - `formatUtcDay(dateStr)` uses `Intl.DateTimeFormat("en-GB", {day:"numeric", month:"short", timeZone:"UTC"})`, giving "4 Dec".
  - `roundedBarPath(x, y, w, h, r=4, end:"top"|"bottom")` rounds only the outer end.
- chart-tooltip.tsx: absolutely positioned div inside a `relative` chart wrapper, `pointer-events-none`, popover surface (`bg-popover text-popover-foreground border`). A floating overlay may carry the overlay shadow per DESIGN.md. Values use `font-mono tabular-nums`.
- chart-table.tsx: `<ChartTable caption columns rows />` renders `<table className="sr-only">` with caption and th scope attributes.
- diverging-bars.tsx: props `{ data: DailyBucket[] }` where DailyBucket is `{date,scans,new,fixed,reopened}`. Define a local type, because Task 3 maps API types onto it.
  - One y axis: domain [-niceMax(max fixed), niceMax(max new)], with a zero baseline drawn in `stroke-foreground`. Muted horizontal grid lines use `stroke-border`. Y tick labels use `font-mono text-[10px] fill-muted-foreground`. X labels appear only at the first of each month and at the ends.
  - New bars go above in `fill-status-error` and fixed bars below in `fill-status-ok`. Bar width = band minus 2px gap. Use `roundedBarPath` so the outer ends get a 4px radius.
  - Reopened is a 2px `stroke-status-warning` horizontal tick at its height above the baseline, spanning the bar width.
  - A legend with text labels for all three series ("New", "Fixed", "Reopened") means colour is never the only identifier.
  - Hover: an invisible full-height rect per day sets the hovered index and draws a 1px `stroke-muted-foreground` crosshair plus the tooltip ("4 Dec" / New 3 / Fixed 2 / Reopened 1).
  - `svg role="img"` with aria-label summarising totals, plus a ChartTable.
- calendar-heatmap.tsx: props `{ data: {date, scans}[] }`. Pad so columns are ISO weeks with rows Mon to Sun. Cells are 11px squares with 2px gaps and rx=2, filled with `RAMP_CLASSES[rampStep]`. Show month labels above the first column of each month and Mon/Wed/Fri row labels in mono. Each cell has aria-label and title "{n} scans on {d}" and shows the tooltip on hover. Add a "Fewer [5 swatches] More" legend and a ChartTable (date, scans; non-zero days only, plus a caption with the total).
- matrix-heatmap.tsx: props `{ rows: HotspotRow[] }`. Use a CSS grid of HTML cells rather than SVG, since text-in-cell is simpler and accessible. Column headers are Critical/High/Medium/Low/Info, each preceded by its `bg-severity-*` dot and label text. Cell background = ramp class from rampStep(count, global max). Non-zero cells print the count in `font-mono tabular-nums` with rampTextClass. Cells have 2px gaps and 4px radius. Repository names are truncated with a title attribute. Every cell has an aria-label.
- top-rules.tsx: ranked `<ol>` with rule_name (rule_id in mono muted underneath), a thin 4px `bg-chart-2` bar scaled to the max count, and the count in mono.
- dot-plot.tsx: props `{ points: DurationPoint[], median: number|null, start: string, end: string }`. Time x scale and linear y from 0 to niceMax with one y axis, tick labels formatted as durations (`45s`, `2m 10s`). Full scans are `<circle r=3 className="fill-foreground">`. Incremental scans are `<circle r=3 className="fill-background stroke-foreground" strokeWidth=1.5>`. Mode is encoded by shape only. The median is a dashed `stroke-muted-foreground` line with a direct text label "median 42s" at the right end. The legend has the two mark samples with "Full scan" / "Incremental scan" labels. Hover shows a tooltip with repo, date and duration. Include a ChartTable.
- stacked-bar.tsx: generic props `{ segments: {key,label,count,className}[] }`. One horizontal bar 12px tall, with segment widths proportional to count, 2px gaps, and a 4px radius on the outer ends. The legend lists every segment as swatch + label + mono count. Include a ChartTable.

charts.test.tsx (write first): cover every behavior bullet with small inline fixtures using `render` from Testing Library. The ResizeObserver fallback is exercised implicitly because jsdom lacks it.
  </action>
  <verify>
    <automated>cd platform/frontend && npx vitest run src/components/analytics/charts.test.tsx --maxWorkers=4 && npx tsc --noEmit && npx eslint src/components/analytics</automated>
  </verify>
  <done>Chart tests pass. tsc and eslint are clean. Every file in src/components/analytics is under 250 lines (check with `wc -l`). No new dependency appears in package.json. Commit `feat(261210-ctm): hand-written SVG analytics charts`.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 3: Data hook, /analytics page, sidebar entry, docs and full verification</name>
  <files>platform/frontend/src/lib/api/analytics.ts, platform/frontend/src/components/analytics/format.ts, platform/frontend/src/components/analytics/fixtures.ts, platform/frontend/src/components/analytics/range-control.tsx, platform/frontend/src/components/analytics/metric-tiles.tsx, platform/frontend/src/components/analytics/summary-blocks.tsx, platform/frontend/src/components/analytics/analytics-view.tsx, platform/frontend/src/components/analytics/analytics.test.tsx, platform/frontend/src/app/(app)/analytics/page.tsx, platform/frontend/src/components/app-sidebar.tsx, platform/frontend/src/components/app-sidebar.test.tsx, docs/API_CONTRACTS.md</files>
  <behavior>
    - Given the fixture (current scans_completed 42, previous 30), the tiles show "42" and "+12 vs previous 90 days". When equal, they show "No change vs previous 90 days". Median 95s vs 110s shows "1m 35s" and "-15s vs previous 90 days". A null median shows "—" with "No completed scans".
    - When every daily row has scans 0, scan-dependent sections show "No scans in the last 90 days. Run a scan from Repositories." with a link to /repositories, and no chart SVG renders for them.
    - Clicking "30 days" calls router.replace("/analytics?days=30") and the next fetch hits /api/v1/analytics/overview?days=30. An invalid `?days=7` in the URL falls back to 90.
    - On API failure (problemResponse 500), QueryError renders and no metric figures or charts render.
    - The sidebar renders an "Analytics" link to /analytics between Findings and Pipelines, and PAGE_TITLES["/analytics"] === "Analytics".
  </behavior>
  <action>
- lib/api/analytics.ts: `export type AnalyticsOverviewOut = Schemas["AnalyticsOverviewOut"]` plus aliases for the nested types. `ANALYTICS_DAYS = [30, 90, 180] as const` and `type AnalyticsDays`. `parseDays(raw: string|null): AnalyticsDays` (default 90). `analyticsKey(days) = ["analytics", "overview", days]`. `useAnalyticsOverview(days)` follows the findings.ts pattern with `placeholderData: keepPreviousData`.
- format.ts:
  - `formatDuration(seconds)` gives "45s", "1m 35s", "1h 2m".
  - `formatCount` uses Intl.NumberFormat en-GB.
  - `deltaPhrase(current, previous, days, kind:"count"|"duration")` gives "+12 vs previous 90 days" / "-3 vs ..." / "No change vs ..." / "No earlier data" when previous median is null. Use a plain hyphen-minus or U+2212 consistently.
- fixtures.ts: `sampleOverview(overrides)` and `emptyOverview(days)` built from the generated types.
- range-control.tsx: a segmented group of 3 buttons ("30 days", "90 days", "180 days") with `aria-pressed`. Copy the visual pattern from findings-filters-bar.tsx; do not import from it. Wrap in `role="group" aria-label="Time range"`.
- metric-tiles.tsx: 4 tiles in a responsive grid (Scans completed, Findings fixed, Files scanned, Median scan time). Each has a label (muted, sentence case), a big figure (`font-mono tabular-nums text-2xl font-medium`), and the delta phrase in muted text. Do not colour deltas (colour is only for state per DESIGN.md). No sparklines.
- summary-blocks.tsx: three Cards.
  - "Scan outcomes": a StackedBar with segments completed `bg-status-ok`, completed with errors `bg-status-warning`, failed `bg-status-error`, cancelled `bg-status-neutral`.
  - "AI analysis": a two-column `<dl>` with Files analysed; Findings reported / rejected; Hints confirmed / rejected; Scans without AI, all in mono figures.
  - "Fix proposals": a StackedBar for passed/failed/not applicable (ok/error/neutral) plus "PRs opened N · merged M". Add the caption "Verdicts from static checks. No sandbox validation was run." (honesty rule; see objective).
- analytics-view.tsx (client component): reads `?days=` via useSearchParams and parseDays, and on change calls `router.replace("/analytics?days=N")` (omit the param for 90 if you prefer, but keep the test consistent). Renders `PageHeader title="Analytics" description="What the scanner has done over the selected period."` with RangeControl at the right. Then:
  - Loading: skeletons sized like each section.
  - Error: `<QueryError what="analytics" .../>` only. Render no tiles or charts, so no fake numbers.
  - Data: sections in decision order inside Cards (14px radius via the existing Card, no in-page shadows):
    1. tiles
    2. "New and fixed findings per day" DivergingBars, full width and tallest (~280px)
    3. "Scan activity" CalendarHeatmap
    4. grid with "Open findings by repository and severity" MatrixHeatmap (about 2/3 width) beside "Top rules by open findings" TopRules (about 1/3). Subtitle: "Current open and reopened findings; not limited to the period." Own empty state "No open findings."
    5. "Scan duration" DotPlot using totals.current.median_duration_seconds
    6. summary-blocks row.
  - `hasScans = daily.some(d => d.scans > 0)`. When false, sections 2, 3, 5 and the outcomes/AI blocks render the empty state "No scans in the last {days} days. Run a scan from Repositories." with a next/link to /repositories (dashed border, 8px radius per DESIGN.md). Tiles still render the real zeros.
  - Keep the file under 250 lines by extracting a local `Section` (Card + title + description) component if needed.
- app/(app)/analytics/page.tsx: same Suspense + Skeleton fallback structure as findings/page.tsx, rendering `<AnalyticsView/>`.
- app-sidebar.tsx: insert `{ href: "/analytics", label: "Analytics", icon: ChartColumn }` between Findings and Pipelines in MAIN_NAV and add `ChartColumn` to the lucide import. First confirm the export exists with `grep -c "ChartColumn\b" node_modules/lucide-react/dist/lucide-react.d.ts`. If it is missing, use `ChartColumnBig` and note it in the summary. Change nothing else in the file. Update app-sidebar.test.tsx only if it enumerates nav items; otherwise add one assertion for the Analytics link and its title.
- analytics.test.tsx (write first): cover the behavior bullets. Mock `next/navigation` as findings.test.tsx does, with a `replace` spy and a controllable `useSearchParams`. Stub fetch with jsonResponse/problemResponse and assert the requested URL contains `days=30` after the click.
- docs/API_CONTRACTS.md does not exist yet. Create it with a short header saying the generated `platform/frontend/src/lib/api/openapi.json` is the authoritative full contract and this file records endpoints as they are added. Then add a section "GET /api/v1/analytics/overview — Status: Implemented (quick 261210-ctm)" covering auth (session cookie, 401), the query param days ∈ {30,90,180} default 90 with 422 otherwise, UTC day buckets, each response field and its definition (including the completed_with_errors rule, hotspots being current-state, median null semantics, the 500-point cap, and remediation verdicts being static-check roll-ups with no sandbox validation), and tenant scoping by organization_id in the service.
- Final verification: run the full frontend suite and the backend suite once more. Run `git diff --stat main...HEAD` and confirm only planned files changed.
  </action>
  <verify>
    <automated>cd platform/frontend && npx vitest run --maxWorkers=4 && npx tsc --noEmit && npx eslint src && cd ../backend && uv run pytest -q && uv run ruff check . && uv run mypy</automated>
  </verify>
  <done>All frontend and backend tests pass. tsc, eslint, ruff and mypy are clean. /analytics is reachable from the sidebar. docs/API_CONTRACTS.md documents the endpoint as Implemented. The diff touches only planned files. Commit `feat(261210-ctm): analytics page, nav entry and API contract doc`. Report actual command results in the SUMMARY, including that visual and dark-mode contrast of the ramp were checked from token values only (not browser-sampled) unless the executor rendered the page.</done>
</task>

</tasks>

<threat_model>
## Trust Boundaries

| Boundary | Description |
|----------|-------------|
| browser -> GET /api/v1/analytics/overview | untrusted query param `days`, session cookie |
| DB rows -> rendered UI | repository names, rule names and ai_summary values come from untrusted repository content and AI output |

## STRIDE Threat Register

| Threat ID | Category | Component | Disposition | Mitigation Plan |
|-----------|----------|-----------|-------------|-----------------|
| T-ctm-01 | Information disclosure | AnalyticsService queries | mitigate | Every select filters `organization_id == scope.organization_id`. A cross-org seeded test asserts isolation |
| T-ctm-02 | Elevation of privilege | analytics router | mitigate | `protected_router` + `CurrentScope`. test_route_security walk + explicit 401 test |
| T-ctm-03 | Denial of service | days param / duration points | mitigate | days restricted to {30,90,180} (422 otherwise). duration_points capped at 500. hotspot rows capped at 20, top rules at 10. Aggregation done in SQL GROUP BY |
| T-ctm-04 | Tampering/XSS | chart labels (repo full_name, rule_name) | mitigate | Rendered only as React text nodes / SVG `<text>` children. No dangerouslySetInnerHTML or innerHTML |
| T-ctm-05 | Information disclosure | ai_summary aggregation | accept | ai_summary is secret-free by construction (AiScanSummary). Only five integer keys are read |
| T-ctm-06 | Repudiation | read-only endpoint | accept | No state change, so no audit event, consistent with findings summary |
</threat_model>

<verification>
- Backend: `uv run pytest -q`, `uv run ruff check .`, `uv run mypy` all green from platform/backend.
- Frontend: `npx vitest run --maxWorkers=4`, `npx tsc --noEmit`, `npx eslint src` all green from platform/frontend.
- `grep -n "analytics/overview" platform/frontend/src/lib/api/openapi.json` finds the path.
- `grep -n '"/analytics"' platform/frontend/src/components/app-sidebar.tsx` finds the nav entry.
- `git diff --stat main...HEAD` lists only files in files_modified.
</verification>

<success_criteria>
- One authenticated, org-scoped, read-only aggregate endpoint with correct UTC buckets, previous-period totals, outcome classification, hotspots, AI and remediation stats, proven by tests against real Postgres.
- An /analytics page with tiles, diverging daily bars, calendar heatmap, repository x severity matrix + top rules, duration dot plot, outcomes/AI/fix-proposal blocks. All fed by real data, with honest empty, loading and error states and hidden data tables.
- No new runtime dependencies. Files under 250 lines. Docs updated with the endpoint marked Implemented.
</success_criteria>

<output>
Create `.planning/quick/261210-ctm-analytics-page-scanner-activity-charts-b/261210-ctm-SUMMARY.md` when done.
</output>
