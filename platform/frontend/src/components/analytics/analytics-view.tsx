"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { PageHeader } from "@/components/page-header";
import { QueryError } from "@/components/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import {
  type AnalyticsDays,
  type AnalyticsOverviewOut,
  parseDays,
  useAnalyticsOverview,
} from "@/lib/api/analytics";

import { CalendarHeatmap } from "./calendar-heatmap";
import { DivergingBars } from "./diverging-bars";
import { DotPlot } from "./dot-plot";
import { MatrixHeatmap } from "./matrix-heatmap";
import { MetricTiles } from "./metric-tiles";
import { RangeControl } from "./range-control";
import { NoScans, Section } from "./section";
import { SummaryBlocks } from "./summary-blocks";
import { TopRules } from "./top-rules";

function LoadingState() {
  return (
    <div
      className="flex flex-col gap-4"
      aria-busy="true"
      aria-label="Loading analytics"
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-24 w-full" />
        ))}
      </div>
      <Skeleton className="h-[340px] w-full" />
      <Skeleton className="h-44 w-full" />
      <Skeleton className="h-64 w-full" />
      <Skeleton className="h-64 w-full" />
    </div>
  );
}

function Sections({ overview }: { overview: AnalyticsOverviewOut }) {
  const days = overview.range.days;
  const hasScans = overview.daily.some((d) => d.scans > 0);
  const empty = hasScans ? null : <NoScans days={days} />;
  const { rows, top_rules } = overview.hotspots;
  return (
    <div className="flex flex-col gap-4">
      <MetricTiles overview={overview} />
      <Section
        title="New and fixed findings per day"
        description="New findings above the line, fixed below, reopened as a tick. UTC days."
      >
        {empty ?? <DivergingBars data={overview.daily} />}
      </Section>
      {/* Activity calendar is narrow by nature; pair it with the duration plot */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[auto_minmax(0,1fr)]">
        <Section title="Scan activity" description="Scans finished per UTC day.">
          {empty ?? <CalendarHeatmap data={overview.daily} />}
        </Section>
        <Section
          title="Scan duration"
          description="Completed scans in the period, with the period median."
        >
          {empty ?? (
            <DotPlot
              points={overview.duration_points}
              median={overview.totals.current.median_duration_seconds}
              start={overview.range.start}
              end={overview.range.end}
            />
          )}
        </Section>
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Section
          title="Open findings by repository and severity"
          description="Current open and reopened findings; not limited to the period."
          className="lg:col-span-2"
        >
          {rows.length ? (
            <MatrixHeatmap rows={rows} />
          ) : (
            <p className="text-sm text-muted-foreground">No open findings.</p>
          )}
        </Section>
        <Section
          title="Top rules by open findings"
          description="Current state; not limited to the period."
        >
          {top_rules.length ? (
            <TopRules rules={top_rules} />
          ) : (
            <p className="text-sm text-muted-foreground">No open findings.</p>
          )}
        </Section>
      </div>
      <SummaryBlocks overview={overview} emptyState={empty} />
    </div>
  );
}

export function AnalyticsView() {
  const router = useRouter();
  const params = useSearchParams();
  const [days, setDays] = useState<AnalyticsDays>(() =>
    parseDays(params.get("days")),
  );
  const query = useAnalyticsOverview(days);

  function changeDays(next: AnalyticsDays) {
    setDays(next);
    router.replace(`/analytics?days=${next}`);
  }

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <PageHeader
          title="Analytics"
          description="What the scanner has done over the selected period."
        />
        <RangeControl value={days} onChange={changeDays} />
      </div>
      {query.isPending ? (
        <LoadingState />
      ) : query.isError ? (
        <QueryError
          what="analytics"
          error={query.error}
          onRetry={() => void query.refetch()}
        />
      ) : (
        <Sections overview={query.data} />
      )}
    </div>
  );
}
