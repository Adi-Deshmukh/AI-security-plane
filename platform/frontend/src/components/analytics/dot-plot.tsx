"use client";

import { useState } from "react";

import { ChartTable } from "./chart-table";
import { ChartTooltip } from "./chart-tooltip";
import { formatDuration, formatUtcDay, linearScale, niceMax } from "./scales";
import { useChartWidth } from "./use-chart-width";

export interface DurationPoint {
  finished_at: string;
  duration_seconds: number;
  mode: "full" | "incremental";
  repository_full_name: string;
}

const HEIGHT = 220;
const M = { top: 12, right: 88, bottom: 24, left: 52 };
const R = 4; // 8px markers

/** Completed-scan durations over time; mode is encoded by shape (filled vs ring), not colour. */
export function DotPlot({
  points,
  median,
  start,
  end,
}: {
  points: DurationPoint[];
  median: number | null;
  start: string;
  end: string;
}) {
  const [ref, width] = useChartWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const t0 = new Date(start).getTime();
  const t1 = new Date(end).getTime();
  const x = linearScale(
    [t0, t1],
    [M.left, Math.max(M.left + 1, width - M.right)],
  );
  const top = niceMax(
    Math.max(median ?? 0, ...points.map((p) => p.duration_seconds)),
  );
  const y = linearScale([0, top], [HEIGHT - M.bottom, M.top]);
  const ticks = [0, top / 2, top];
  const hovered = hover === null ? null : points[hover];

  return (
    <div>
      <div
        data-testid="legend"
        className="mb-2 flex gap-4 text-xs text-muted-foreground"
      >
        <span className="flex items-center gap-1.5">
          <svg aria-hidden width={10} height={10}>
            <circle cx={5} cy={5} r={R} className="fill-foreground" />
          </svg>
          Full scan
        </span>
        <span className="flex items-center gap-1.5">
          <svg aria-hidden width={10} height={10}>
            <circle
              cx={5}
              cy={5}
              r={R - 0.75}
              className="fill-background stroke-foreground"
              strokeWidth={1.5}
            />
          </svg>
          Incremental scan
        </span>
      </div>
      <div ref={ref} className="relative">
        <svg
          role="img"
          aria-label={`Scan duration: ${points.length} completed scans${median === null ? "" : `, median ${formatDuration(median)}`}.`}
          width={width}
          height={HEIGHT}
          onMouseLeave={() => setHover(null)}
        >
          {ticks.map((t) => (
            <g key={t}>
              <line
                x1={M.left}
                x2={width - M.right}
                y1={y(t)}
                y2={y(t)}
                className={t === 0 ? "stroke-foreground" : "stroke-border"}
                strokeWidth={1}
              />
              <text
                x={M.left - 6}
                y={y(t)}
                dy="0.32em"
                textAnchor="end"
                className="fill-muted-foreground font-mono text-[10px]"
              >
                {formatDuration(t)}
              </text>
            </g>
          ))}
          <text
            x={M.left}
            y={HEIGHT - 6}
            className="fill-muted-foreground text-[10px]"
          >
            {formatUtcDay(start)}
          </text>
          <text
            x={width - M.right}
            y={HEIGHT - 6}
            textAnchor="end"
            className="fill-muted-foreground text-[10px]"
          >
            {formatUtcDay(end)}
          </text>
          {median !== null ? (
            <g>
              <line
                x1={M.left}
                x2={width - M.right}
                y1={y(median)}
                y2={y(median)}
                className="stroke-muted-foreground"
                strokeWidth={1}
                strokeDasharray="4 3"
              />
              <text
                x={width - M.right + 6}
                y={y(median)}
                dy="0.32em"
                className="fill-muted-foreground font-mono text-[10px]"
              >
                {`median ${formatDuration(median)}`}
              </text>
            </g>
          ) : null}
          {points.map((p, i) => {
            const cx = x(new Date(p.finished_at).getTime());
            const cy = y(p.duration_seconds);
            return (
              <g key={`${p.finished_at}-${i}`} onMouseEnter={() => setHover(i)}>
                <circle cx={cx} cy={cy} r={R * 2} fill="transparent" />
                {p.mode === "full" ? (
                  <circle
                    data-testid="dot"
                    cx={cx}
                    cy={cy}
                    r={R}
                    className="fill-foreground"
                  />
                ) : (
                  <circle
                    data-testid="dot"
                    cx={cx}
                    cy={cy}
                    r={R - 0.75}
                    className="fill-background stroke-foreground"
                    strokeWidth={1.5}
                  />
                )}
              </g>
            );
          })}
        </svg>
        {hovered && hover !== null ? (
          <ChartTooltip
            x={x(new Date(hovered.finished_at).getTime())}
            y={y(hovered.duration_seconds)}
            containerWidth={width}
            title={hovered.repository_full_name}
            rows={[
              { label: "Finished", value: formatUtcDay(hovered.finished_at) },
              {
                label: "Duration",
                value: formatDuration(hovered.duration_seconds),
              },
              {
                label: "Mode",
                value: hovered.mode === "full" ? "Full" : "Incremental",
              },
            ]}
          />
        ) : null}
      </div>
      <ChartTable
        caption="Completed scan durations"
        columns={["Finished", "Repository", "Mode", "Duration"]}
        rows={points.map((p) => [
          formatUtcDay(p.finished_at),
          p.repository_full_name,
          p.mode,
          formatDuration(p.duration_seconds),
        ])}
      />
    </div>
  );
}
