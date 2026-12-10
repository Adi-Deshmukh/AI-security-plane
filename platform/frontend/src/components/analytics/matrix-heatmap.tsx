import { RAMP_BG_CLASSES, rampStep, rampTextClass } from "./scales";

export interface HotspotRow {
  repository_id: string;
  repository_full_name: string;
  critical: number;
  high: number;
  medium: number;
  low: number;
  info: number;
  total: number;
}

const SEVERITIES = [
  { key: "critical", label: "Critical", dot: "bg-severity-critical" },
  { key: "high", label: "High", dot: "bg-severity-high" },
  { key: "medium", label: "Medium", dot: "bg-severity-medium" },
  { key: "low", label: "Low", dot: "bg-severity-low" },
  { key: "info", label: "Info", dot: "bg-severity-info" },
] as const;

/** Repository x severity counts of open findings; the ink ramp encodes the count. */
export function MatrixHeatmap({ rows }: { rows: HotspotRow[] }) {
  const max = Math.max(
    0,
    ...rows.flatMap((r) => SEVERITIES.map((s) => r[s.key])),
  );
  return (
    <div
      role="table"
      aria-label="Open findings by repository and severity"
      className="text-xs"
    >
      <div
        role="row"
        className="grid grid-cols-[minmax(8rem,1fr)_repeat(5,minmax(3rem,4.5rem))] gap-0.5 pb-1"
      >
        <span role="columnheader" className="text-muted-foreground">
          Repository
        </span>
        {SEVERITIES.map((s) => (
          <span
            key={s.key}
            role="columnheader"
            className="flex items-center justify-center gap-1.5 text-muted-foreground"
          >
            <span aria-hidden className={`size-2 rounded-full ${s.dot}`} />
            {s.label}
          </span>
        ))}
      </div>
      {rows.map((r) => (
        <div
          key={r.repository_id}
          role="row"
          className="grid grid-cols-[minmax(8rem,1fr)_repeat(5,minmax(3rem,4.5rem))] gap-0.5 pb-0.5"
        >
          <span
            role="rowheader"
            title={r.repository_full_name}
            className="truncate self-center pr-2 font-mono"
          >
            {r.repository_full_name}
          </span>
          {SEVERITIES.map((s) => {
            const count = r[s.key];
            const step = rampStep(count, max);
            return (
              <span
                key={s.key}
                role="cell"
                aria-label={`${r.repository_full_name}: ${count} ${s.key}`}
                title={`${r.repository_full_name}: ${count} ${s.key}`}
                className={`flex h-7 items-center justify-center rounded font-mono tabular-nums ${RAMP_BG_CLASSES[step]} ${rampTextClass(step)}`}
              >
                {count > 0 ? count : ""}
              </span>
            );
          })}
        </div>
      ))}
    </div>
  );
}
