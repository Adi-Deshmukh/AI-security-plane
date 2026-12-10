import { Card } from "@/components/ui/card";
import type { AnalyticsOverviewOut } from "@/lib/api/analytics";

import { deltaPhrase, formatCount, formatDuration } from "./format";

interface Tile {
  label: string;
  value: string;
  delta: string;
}

/** Headline figures for the period, each compared with the period before it. Deltas are not coloured. */
export function MetricTiles({ overview }: { overview: AnalyticsOverviewOut }) {
  const { current, previous } = overview.totals;
  const days = overview.range.days;
  const median = current.median_duration_seconds;
  const tiles: Tile[] = [
    {
      label: "Scans completed",
      value: formatCount(current.scans_completed),
      delta: deltaPhrase(
        current.scans_completed,
        previous.scans_completed,
        days,
        "count",
      ),
    },
    {
      label: "Findings fixed",
      value: formatCount(current.findings_fixed),
      delta: deltaPhrase(
        current.findings_fixed,
        previous.findings_fixed,
        days,
        "count",
      ),
    },
    {
      label: "Files scanned",
      value: formatCount(current.files_scanned),
      delta: deltaPhrase(
        current.files_scanned,
        previous.files_scanned,
        days,
        "count",
      ),
    },
    {
      label: "Median scan time",
      value: median === null ? "—" : formatDuration(median),
      delta:
        median === null
          ? "No completed scans"
          : deltaPhrase(
              median,
              previous.median_duration_seconds,
              days,
              "duration",
            ),
    },
  ];
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {tiles.map((t) => (
        <Card
          key={t.label}
          data-testid="metric-tile"
          className="gap-1 px-5 py-4"
        >
          <p className="text-sm text-muted-foreground">{t.label}</p>
          <p className="text-3xl leading-9 font-medium tracking-[-0.02em]">
            {t.value}
          </p>
          <p className="text-xs text-muted-foreground">{t.delta}</p>
        </Card>
      ))}
    </div>
  );
}
