"use client";

import { useState } from "react";

import { ChartTable } from "./chart-table";
import { ChartTooltip } from "./chart-tooltip";
import { formatUtcDay, linearScale, niceMax, roundedBarPath } from "./scales";
import { useChartWidth } from "./use-chart-width";

export interface DailyBucket {
  date: string;
  scans: number;
  new: number;
  fixed: number;
  reopened: number;
}

const HEIGHT = 280;
const M = { top: 12, right: 8, bottom: 24, left: 36 };

/** New findings above a zero baseline, fixed findings below, reopened as a tick. One y axis. */
export function DivergingBars({ data }: { data: DailyBucket[] }) {
  const [ref, width] = useChartWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);

  const top = niceMax(
    Math.max(0, ...data.map((d) => Math.max(d.new, d.reopened))),
  );
  const bottom = niceMax(Math.max(0, ...data.map((d) => d.fixed)));
  const y = linearScale([-bottom, top], [HEIGHT - M.bottom, M.top]);
  const plotW = Math.max(1, width - M.left - M.right);
  const band = plotW / Math.max(1, data.length);
  const barW = Math.max(1, band - 2);
  const zero = y(0);
  // Counts are whole numbers: drop half-step ticks that would read as fractions.
  const ticks = [...new Set([top, top / 2, 0, -bottom / 2, -bottom])].filter(Number.isInteger);

  const totals = data.reduce(
    (acc, d) => ({
      new: acc.new + d.new,
      fixed: acc.fixed + d.fixed,
      reopened: acc.reopened + d.reopened,
    }),
    { new: 0, fixed: 0, reopened: 0 },
  );
  const hovered = hover === null ? null : data[hover];
  const xLabelIdx = data
    .map((d, i) => i)
    .filter(
      (i) => i === 0 || i === data.length - 1 || data[i].date.endsWith("-01"),
    );

  return (
    <div>
      <div
        data-testid="legend"
        className="mb-2 flex flex-wrap gap-4 text-xs text-muted-foreground"
      >
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="size-2.5 rounded-sm bg-status-error" />
          New
        </span>
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="size-2.5 rounded-sm bg-status-ok" />
          Fixed
        </span>
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="h-0.5 w-3 bg-status-warning" />
          Reopened
        </span>
      </div>
      <div ref={ref} className="relative">
        <svg
          role="img"
          aria-label={`New and fixed findings per day: ${totals.new} new, ${totals.fixed} fixed, ${totals.reopened} reopened.`}
          width={width}
          height={HEIGHT}
          onMouseLeave={() => setHover(null)}
        >
          {ticks.map((t) => (
            <g key={t}>
              {t !== 0 ? (
                <line
                  x1={M.left}
                  x2={width - M.right}
                  y1={y(t)}
                  y2={y(t)}
                  className="stroke-border"
                  strokeWidth={1}
                />
              ) : null}
              <text
                x={M.left - 6}
                y={y(t)}
                dy="0.32em"
                textAnchor="end"
                className="fill-muted-foreground font-mono text-[10px]"
              >
                {Math.abs(t)}
              </text>
            </g>
          ))}
          {data.map((d, i) => {
            const x = M.left + i * band + 1;
            return (
              <g key={d.date}>
                <path
                  d={roundedBarPath(
                    x,
                    y(d.new),
                    barW,
                    zero - y(d.new),
                    4,
                    "top",
                  )}
                  className="fill-status-error"
                />
                <path
                  d={roundedBarPath(
                    x,
                    zero,
                    barW,
                    y(-d.fixed) - zero,
                    4,
                    "bottom",
                  )}
                  className="fill-status-ok"
                />
                {d.reopened > 0 ? (
                  <line
                    x1={x}
                    x2={x + barW}
                    y1={y(d.reopened)}
                    y2={y(d.reopened)}
                    className="stroke-status-warning"
                    strokeWidth={2}
                  />
                ) : null}
              </g>
            );
          })}
          <line
            x1={M.left}
            x2={width - M.right}
            y1={zero}
            y2={zero}
            className="stroke-foreground"
            strokeWidth={1}
          />
          {xLabelIdx.map((i) => (
            <text
              key={i}
              x={M.left + i * band + band / 2}
              y={HEIGHT - 6}
              textAnchor={
                i === 0 ? "start" : i === data.length - 1 ? "end" : "middle"
              }
              className="fill-muted-foreground text-[10px]"
            >
              {formatUtcDay(data[i].date)}
            </text>
          ))}
          {hover !== null ? (
            <line
              x1={M.left + hover * band + band / 2}
              x2={M.left + hover * band + band / 2}
              y1={M.top}
              y2={HEIGHT - M.bottom}
              className="stroke-muted-foreground"
              strokeWidth={1}
            />
          ) : null}
          {data.map((d, i) => (
            <rect
              key={d.date}
              data-testid="bar-hit"
              x={M.left + i * band}
              y={M.top}
              width={band}
              height={HEIGHT - M.top - M.bottom}
              fill="transparent"
              onMouseEnter={() => setHover(i)}
            />
          ))}
        </svg>
        {hovered && hover !== null ? (
          <ChartTooltip
            x={M.left + hover * band + band / 2}
            y={M.top}
            containerWidth={width}
            title={formatUtcDay(hovered.date)}
            rows={[
              { label: "New", value: hovered.new, swatch: "bg-status-error" },
              { label: "Fixed", value: hovered.fixed, swatch: "bg-status-ok" },
              {
                label: "Reopened",
                value: hovered.reopened,
                swatch: "bg-status-warning",
              },
            ]}
          />
        ) : null}
      </div>
      <ChartTable
        caption="New, fixed and reopened findings per UTC day"
        columns={["Date", "New", "Fixed", "Reopened"]}
        rows={data.map((d) => [
          formatUtcDay(d.date),
          d.new,
          d.fixed,
          d.reopened,
        ])}
      />
    </div>
  );
}
