import type { ReactNode } from "react";

import type { AnalyticsOverviewOut } from "@/lib/api/analytics";

import { formatCount } from "./format";
import { Section } from "./section";
import { StackedBar } from "./stacked-bar";

/** Outcomes, AI stage totals and fix-proposal verdicts for the period. */
export function SummaryBlocks({
  overview,
  emptyState,
}: {
  overview: AnalyticsOverviewOut;
  /** Rendered instead of scan-dependent content when the period has no scans. */
  emptyState: ReactNode | null;
}) {
  const { outcomes, ai, remediation } = overview;
  const aiRows: [string, string][] = [
    ["Files analysed", formatCount(ai.files_analyzed)],
    ["Findings reported", formatCount(ai.findings_reported)],
    ["Findings rejected", formatCount(ai.findings_rejected)],
    ["Hints confirmed", formatCount(ai.hints_confirmed)],
    ["Hints rejected", formatCount(ai.hints_rejected)],
    ["Scans without AI", formatCount(ai.scans_without_ai)],
  ];
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <Section
        title="Scan outcomes"
        description="Terminal scans that finished in the period."
      >
        {emptyState ?? (
          <StackedBar
            caption="Scan outcomes"
            segments={[
              {
                key: "completed",
                label: "Completed",
                count: outcomes.completed,
                className: "bg-status-ok",
              },
              {
                key: "completed_with_errors",
                label: "Completed with errors",
                count: outcomes.completed_with_errors,
                className: "bg-status-warning",
              },
              {
                key: "failed",
                label: "Failed",
                count: outcomes.failed,
                className: "bg-status-error",
              },
              {
                key: "cancelled",
                label: "Cancelled",
                count: outcomes.cancelled,
                className: "bg-status-neutral",
              },
            ]}
          />
        )}
      </Section>
      <Section
        title="AI analysis"
        description="Totals from completed scans in the period."
      >
        {emptyState ?? (
          <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 text-sm">
            {aiRows.map(([label, value]) => (
              <div key={label} className="contents">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="text-right font-mono tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
        )}
      </Section>
      <Section
        title="Fix proposals"
        description="Proposals created in the period."
      >
        <StackedBar
          caption="Fix proposal check verdicts"
          segments={[
            {
              key: "passed",
              label: "Passed",
              count: remediation.passed,
              className: "bg-status-ok",
            },
            {
              key: "failed",
              label: "Failed",
              count: remediation.failed,
              className: "bg-status-error",
            },
            {
              key: "not_applicable",
              label: "Not applicable",
              count: remediation.not_applicable,
              className: "bg-status-neutral",
            },
          ]}
        />
        <p className="mt-3 text-sm">
          PRs opened{" "}
          <span className="font-mono tabular-nums">
            {formatCount(remediation.prs_opened)}
          </span>
          {" · "}merged{" "}
          <span className="font-mono tabular-nums">
            {formatCount(remediation.prs_merged)}
          </span>
        </p>
        <p className="mt-2 text-xs text-muted-foreground">
          Verdicts from static checks. No sandbox validation was run.
        </p>
      </Section>
    </div>
  );
}
