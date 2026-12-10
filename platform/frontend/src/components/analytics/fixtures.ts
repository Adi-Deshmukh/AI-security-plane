import type {
  AnalyticsOverviewOut,
  PeriodTotalsOut,
} from "@/lib/api/analytics";

/** Test fixtures shaped exactly like the generated API types. */

const END = Date.UTC(2026, 11, 10, 12, 0);

function dailyRows(days: number, scansOn: (i: number) => number) {
  return Array.from({ length: days }, (_, i) => {
    const date = new Date(END - (days - 1 - i) * 86_400_000)
      .toISOString()
      .slice(0, 10);
    const scans = scansOn(i);
    return {
      date,
      scans,
      new: scans ? 2 : 0,
      fixed: scans ? 1 : 0,
      reopened: 0,
    };
  });
}

function zeroTotals(): PeriodTotalsOut {
  return {
    scans_completed: 0,
    scans_failed: 0,
    findings_new: 0,
    findings_fixed: 0,
    files_scanned: 0,
    median_duration_seconds: null,
  };
}

export function emptyOverview(days = 90): AnalyticsOverviewOut {
  return {
    range: {
      days,
      start:
        new Date(END - (days - 1) * 86_400_000).toISOString().slice(0, 10) +
        "T00:00:00Z",
      end: new Date(END).toISOString(),
    },
    totals: { current: zeroTotals(), previous: zeroTotals() },
    daily: dailyRows(days, () => 0),
    duration_points: [],
    outcomes: {
      completed: 0,
      completed_with_errors: 0,
      failed: 0,
      cancelled: 0,
    },
    hotspots: { rows: [], top_rules: [] },
    ai: {
      files_analyzed: 0,
      findings_reported: 0,
      findings_rejected: 0,
      hints_confirmed: 0,
      hints_rejected: 0,
      scans_without_ai: 0,
    },
    remediation: {
      passed: 0,
      failed: 0,
      not_applicable: 0,
      prs_opened: 0,
      prs_merged: 0,
    },
  };
}

export function sampleOverview(
  overrides: Partial<AnalyticsOverviewOut> = {},
): AnalyticsOverviewOut {
  const base = emptyOverview(90);
  return {
    ...base,
    totals: {
      current: {
        scans_completed: 42,
        scans_failed: 2,
        findings_new: 17,
        findings_fixed: 9,
        files_scanned: 1200,
        median_duration_seconds: 95,
      },
      previous: {
        scans_completed: 30,
        scans_failed: 1,
        findings_new: 20,
        findings_fixed: 9,
        files_scanned: 800,
        median_duration_seconds: 110,
      },
    },
    daily: dailyRows(90, (i) => (i % 3 === 0 ? 1 : 0)),
    duration_points: [
      {
        finished_at: "2026-12-01T10:00:00Z",
        duration_seconds: 95,
        mode: "full",
        repository_full_name: "acme/api",
      },
    ],
    outcomes: {
      completed: 38,
      completed_with_errors: 4,
      failed: 2,
      cancelled: 0,
    },
    hotspots: {
      rows: [
        {
          repository_id: "01970000-0000-7000-8000-000000000301",
          repository_full_name: "acme/api",
          critical: 1,
          high: 2,
          medium: 0,
          low: 0,
          info: 0,
          total: 3,
        },
      ],
      top_rules: [
        { rule_id: "INJ-EVAL-PY", rule_name: "eval on input", count: 2 },
      ],
    },
    ai: {
      files_analyzed: 10,
      findings_reported: 4,
      findings_rejected: 1,
      hints_confirmed: 3,
      hints_rejected: 2,
      scans_without_ai: 5,
    },
    remediation: {
      passed: 3,
      failed: 1,
      not_applicable: 0,
      prs_opened: 2,
      prs_merged: 1,
    },
    ...overrides,
  };
}
