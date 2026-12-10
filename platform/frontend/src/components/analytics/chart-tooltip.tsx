import type { ReactNode } from "react";

export interface TooltipRow {
  label: string;
  value: ReactNode;
  /** Optional swatch class (e.g. bg-status-error); the text label always names the series. */
  swatch?: string;
}

/** Floating popover inside a `relative` chart wrapper. Never intercepts the pointer. */
export function ChartTooltip({
  x,
  y,
  title,
  rows,
  containerWidth,
}: {
  x: number;
  y: number;
  title: string;
  rows: TooltipRow[];
  containerWidth: number;
}) {
  const flip = x > containerWidth - 180;
  return (
    <div
      role="tooltip"
      className="pointer-events-none absolute z-10 min-w-36 rounded-lg border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-md"
      style={{
        left: flip ? undefined : x + 12,
        right: flip ? containerWidth - x + 12 : undefined,
        top: Math.max(0, y),
      }}
    >
      <p className="mb-1 font-medium">{title}</p>
      <dl className="grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5">
        {rows.map((row) => (
          <div key={row.label} className="contents">
            <dt className="flex items-center gap-1.5 text-muted-foreground">
              {row.swatch ? (
                <span
                  aria-hidden
                  className={`size-2 rounded-full ${row.swatch}`}
                />
              ) : null}
              {row.label}
            </dt>
            <dd className="text-right font-mono tabular-nums">{row.value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
