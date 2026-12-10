# API Contracts

The authoritative, complete contract is the generated OpenAPI document at
`platform/frontend/src/lib/api/openapi.json` (regenerate with `npm run gen:api` from
`platform/frontend`). This file records endpoints in prose as they are added, with the semantics
the schema alone cannot express. Each entry states its status: Implemented, Partially implemented,
Planned or Deprecated.

All routes are served under `/api/v1`. Errors use RFC 9457 `application/problem+json`.

---

## GET /api/v1/analytics/overview — Status: Implemented (quick 261210-ctm)

Read-only aggregate of what the scanner did over a UTC day range, used by the `/analytics` page.

**Auth.** Requires a valid session cookie (`protected_router`). No session gives `401`. It is a
`GET`, so no CSRF token is required. No audit event is written (no state change).

**Tenant scoping.** Every query filters `organization_id == scope.organization_id` inside
`aiscp.analytics.service` / `aiscp.analytics.breakdown`, which is the single tenant-filter point.

**Query parameters.**

| Name | Type | Default | Rules |
|------|------|---------|-------|
| `days` | integer | `90` | Must be `30`, `90` or `180`. Anything else (including non-integers) gives `422` problem+json. |

**Range.** `today` is the current UTC date. `range.start` is `00:00 UTC` on `today - (days - 1)`,
`range.end` is the request time. The previous period is `[start - days, start)`.

**Response fields (`AnalyticsOverviewOut`).**

| Field | Definition |
|-------|------------|
| `range` | `{days, start, end}` as above. |
| `totals.current` / `totals.previous` | Over terminal scans whose `finished_at` falls in the period: `scans_completed`, `scans_failed`, and over completed scans only `findings_new`, `findings_fixed`, `files_scanned` (sums, 0 when none). `median_duration_seconds` is the median of `finished_at - started_at` over completed scans; it is `null` when there are none, never a stand-in `0`. Failed and cancelled scans are excluded from the median. |
| `daily[]` | Exactly `days` rows, ascending, one per UTC date from `start` to today, zero-filled. `scans` counts terminal scans (completed, failed, cancelled) finishing that UTC day; `new` / `fixed` / `reopened` sum completed scans only. |
| `duration_points[]` | Completed scans with `started_at` in range: `finished_at`, `duration_seconds`, `mode` (`coalesce(mode, requested_mode)`), `repository_full_name`. The 500 most recent, returned in ascending `finished_at` order. |
| `outcomes` | Terminal scans finishing in range. `completed_with_errors` = completed and (`error_count > 0` or `ai_status` in `AI_DEGRADED_STATUSES`: not_configured, key_undecryptable, auth_failed, none_analyzed, config_invalid). `completed` = the remaining completed scans. `failed`, `cancelled` count their own states. Pending and running scans are not counted. |
| `hotspots.rows[]` | **Current state, not limited to the range.** Open and reopened findings per repository, one column per severity (zero-filled) plus `total`. Sorted by total desc then repository name, capped at 20 rows. |
| `hotspots.top_rules[]` | Current open and reopened findings per `rule_id`, ordered by count desc then `rule_id`, capped at 10. |
| `ai` | Sums of `ai_summary` counters (`files_analyzed`, `findings_reported`, `findings_rejected`, `hints_confirmed`, `hints_rejected`) over completed scans in range; `scans_without_ai` counts completed scans in range whose `ai_status` is null or not `ran` / `partial`. |
| `remediation` | Proposals created in range with a parseable `checks` payload, rolled up per proposal: any failed check gives `failed`, else any passed gives `passed`, else `not_applicable`. **These are static check verdicts (patch guards, originating rule, new-findings re-scan). No sandbox or runtime validation ran.** `prs_opened` counts remediation PRs created in range; `prs_merged` counts PRs whose `merged_at` is in range. |

**Limits.** `days` is restricted to three values, aggregation runs in SQL `GROUP BY`,
`duration_points` is capped at 500, hotspot rows at 20 and top rules at 10.
