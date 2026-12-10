/** Pure scale and formatting helpers for the hand-written analytics charts. */

export function linearScale(
  domain: [number, number],
  range: [number, number],
): (value: number) => number {
  const [d0, d1] = domain;
  const [r0, r1] = range;
  const span = d1 - d0 || 1;
  return (value) => r0 + ((value - d0) / span) * (r1 - r0);
}

/** Round a maximum up to a readable axis ceiling (1, 2, 5 x 10^n); 0 becomes 1. */
export function niceMax(n: number): number {
  if (n <= 0) return 1;
  const magnitude = 10 ** Math.floor(Math.log10(n));
  for (const step of [1, 2, 5, 10]) {
    if (step * magnitude >= n) return step * magnitude;
  }
  return 10 * magnitude;
}

/** 0 for no activity, otherwise 1..4 proportional to the maximum. */
export function rampStep(count: number, max: number): number {
  if (count <= 0 || max <= 0) return 0;
  return Math.min(4, Math.max(1, Math.ceil((count / max) * 4)));
}

/** Sequential ink ramp (light -> dark). In `.dark` the chart tokens invert, so step 4 stays highest-contrast. */
export const RAMP_CLASSES = [
  "fill-muted",
  "fill-chart-4",
  "fill-chart-3",
  "fill-chart-2",
  "fill-chart-1",
] as const;

export const RAMP_BG_CLASSES = [
  "bg-muted",
  "bg-chart-4",
  "bg-chart-3",
  "bg-chart-2",
  "bg-chart-1",
] as const;

/**
 * Text colour that stays legible on a ramp cell. chart-3 (#8a8985) is the same in both themes, so
 * it takes dark ink in light mode and the dark surface colour in dark mode.
 */
export function rampTextClass(step: number): string {
  if (step >= 3) return "text-background";
  if (step === 2) return "text-foreground dark:text-background";
  return "text-foreground";
}

const DAY_FORMAT = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});

/** "2026-12-04" or an ISO timestamp -> "4 Dec" (UTC). */
export function formatUtcDay(dateStr: string): string {
  const iso = dateStr.length === 10 ? `${dateStr}T00:00:00Z` : dateStr;
  return DAY_FORMAT.format(new Date(iso));
}

/** A bar path with only its outer end rounded; empty for zero-height bars. */
export function roundedBarPath(
  x: number,
  y: number,
  w: number,
  h: number,
  r = 4,
  end: "top" | "bottom" = "top",
): string {
  if (h <= 0 || w <= 0) return "";
  const rr = Math.min(r, w / 2, h);
  if (end === "top") {
    return [
      `M${x},${y + h}`,
      `V${y + rr}`,
      `Q${x},${y} ${x + rr},${y}`,
      `H${x + w - rr}`,
      `Q${x + w},${y} ${x + w},${y + rr}`,
      `V${y + h}`,
      "Z",
    ].join(" ");
  }
  return [
    `M${x},${y}`,
    `V${y + h - rr}`,
    `Q${x},${y + h} ${x + rr},${y + h}`,
    `H${x + w - rr}`,
    `Q${x + w},${y + h} ${x + w},${y + h - rr}`,
    `V${y}`,
    "Z",
  ].join(" ");
}

/** Duration in seconds -> "45s", "2m 10s", "1h 2m". */
export function formatDuration(seconds: number): string {
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  if (s < 3600) {
    const rest = s % 60;
    return rest ? `${Math.floor(s / 60)}m ${rest}s` : `${Math.floor(s / 60)}m`;
  }
  const minutes = Math.floor((s % 3600) / 60);
  return minutes
    ? `${Math.floor(s / 3600)}h ${minutes}m`
    : `${Math.floor(s / 3600)}h`;
}
