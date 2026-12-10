import { ChartTable } from "./chart-table";

export interface Segment {
  key: string;
  label: string;
  count: number;
  /** Background class; status colours only, always paired with the text label. */
  className: string;
}

/** One 12px horizontal part-to-whole bar; zero segments stay in the legend with 0. */
export function StackedBar({
  caption,
  segments,
}: {
  caption: string;
  segments: Segment[];
}) {
  const total = segments.reduce((sum, s) => sum + s.count, 0);
  const drawn = segments.filter((s) => s.count > 0);
  return (
    <div>
      <div
        role="img"
        aria-label={`${caption}: ${segments.map((s) => `${s.count} ${s.label.toLowerCase()}`).join(", ")}`}
        className="flex h-3 gap-0.5 overflow-hidden rounded bg-muted"
      >
        {drawn.map((s) => (
          <div
            key={s.key}
            data-testid="stacked-segment"
            title={`${s.label}: ${s.count}`}
            className={`h-full first:rounded-l last:rounded-r ${s.className}`}
            style={{ flexGrow: s.count, flexBasis: 0 }}
          />
        ))}
      </div>
      <ul data-testid="legend" className="mt-3 space-y-1 text-xs">
        {segments.map((s) => (
          <li key={s.key} className="flex items-center justify-between gap-3">
            <span className="flex items-center gap-1.5 text-muted-foreground">
              <span
                aria-hidden
                className={`size-2.5 rounded-sm ${s.className}`}
              />
              {s.label}
            </span>
            <span className="font-mono tabular-nums">{s.count}</span>
          </li>
        ))}
      </ul>
      <ChartTable
        caption={`${caption} (${total} in total)`}
        columns={["Category", "Count"]}
        rows={segments.map((s) => [s.label, s.count])}
      />
    </div>
  );
}
