"use client";

import { useState } from "react";

import { ChartTable } from "./chart-table";
import { ChartTooltip } from "./chart-tooltip";
import { RAMP_CLASSES, formatUtcDay, rampStep } from "./scales";

const CELL = 11;
const GAP = 2;
const STEP = CELL + GAP;
const LEFT = 28;
const TOP = 16;
const ROW_LABELS: Record<number, string> = { 0: "Mon", 2: "Wed", 4: "Fri" };
const MONTH = new Intl.DateTimeFormat("en-GB", {
  month: "short",
  timeZone: "UTC",
});

function scansLabel(n: number, day: string): string {
  if (n === 0) return `No scans on ${day}`;
  return `${n} ${n === 1 ? "scan" : "scans"} on ${day}`;
}

/** Scans per UTC day laid out as ISO weeks (columns) x weekdays Mon..Sun (rows). */
export function CalendarHeatmap({
  data,
}: {
  data: { date: string; scans: number }[];
}) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(0, ...data.map((d) => d.scans));
  const firstDow = data.length
    ? (new Date(`${data[0].date}T00:00:00Z`).getUTCDay() + 6) % 7
    : 0;
  const cells = data.map((d, i) => {
    const pos = i + firstDow;
    return { ...d, col: Math.floor(pos / 7), row: pos % 7 };
  });
  const cols = cells.length ? cells[cells.length - 1].col + 1 : 0;
  const width = LEFT + cols * STEP;
  const height = TOP + 7 * STEP;
  const months = cells.filter((c, i) => i === 0 || c.date.endsWith("-01"));
  const total = data.reduce((sum, d) => sum + d.scans, 0);
  const hovered = hover === null ? null : cells[hover];

  return (
    <div>
      <div className="relative overflow-x-auto">
        <svg
          role="img"
          aria-label={`Scan activity: ${total} scans in ${data.length} days.`}
          width={width}
          height={height}
          onMouseLeave={() => setHover(null)}
        >
          {months.map((c) => (
            <text
              key={c.date}
              x={LEFT + c.col * STEP}
              y={10}
              className="fill-muted-foreground text-[10px]"
            >
              {MONTH.format(new Date(`${c.date}T00:00:00Z`))}
            </text>
          ))}
          {Object.entries(ROW_LABELS).map(([row, label]) => (
            <text
              key={label}
              x={0}
              y={TOP + Number(row) * STEP + CELL - 2}
              className="fill-muted-foreground font-mono text-[9px]"
            >
              {label}
            </text>
          ))}
          {cells.map((c, i) => {
            const label = scansLabel(c.scans, formatUtcDay(c.date));
            // Hit target is the full grid step, slightly larger than the drawn square.
            return (
              <g key={c.date} onMouseEnter={() => setHover(i)}>
                <rect
                  x={LEFT + c.col * STEP - 1}
                  y={TOP + c.row * STEP - 1}
                  width={STEP}
                  height={STEP}
                  fill="transparent"
                />
                <rect
                  data-testid="calendar-cell"
                  aria-label={label}
                  x={LEFT + c.col * STEP}
                  y={TOP + c.row * STEP}
                  width={CELL}
                  height={CELL}
                  rx={2}
                  className={RAMP_CLASSES[rampStep(c.scans, max)]}
                >
                  <title>{label}</title>
                </rect>
              </g>
            );
          })}
        </svg>
        {hovered ? (
          <ChartTooltip
            x={LEFT + hovered.col * STEP + CELL}
            y={TOP + hovered.row * STEP}
            containerWidth={width}
            title={formatUtcDay(hovered.date)}
            rows={[{ label: "Scans", value: hovered.scans }]}
          />
        ) : null}
      </div>
      <div className="mt-2 flex items-center gap-1 text-xs text-muted-foreground">
        <span className="mr-1">Fewer</span>
        {RAMP_CLASSES.map((cls) => (
          <svg key={cls} aria-hidden width={CELL} height={CELL}>
            <rect width={CELL} height={CELL} rx={2} className={cls} />
          </svg>
        ))}
        <span className="ml-1">More</span>
      </div>
      <ChartTable
        caption={`Days with scans (${total} scans in total)`}
        columns={["Date", "Scans"]}
        rows={data
          .filter((d) => d.scans > 0)
          .map((d) => [formatUtcDay(d.date), d.scans])}
      />
    </div>
  );
}
