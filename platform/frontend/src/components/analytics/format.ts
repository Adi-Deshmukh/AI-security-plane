import { formatDuration } from "./scales";

export { formatDuration };

const COUNT = new Intl.NumberFormat("en-GB");

export function formatCount(n: number): string {
  return COUNT.format(n);
}

/**
 * "+12 vs previous 90 days", "-15s vs previous 90 days", "No change vs previous 90 days", or
 * "No earlier data" when the previous value is unknown. Uses a plain hyphen-minus for negatives.
 */
export function deltaPhrase(
  current: number | null,
  previous: number | null,
  days: number,
  kind: "count" | "duration",
): string {
  const suffix = `vs previous ${days} days`;
  if (previous === null || current === null) return "No earlier data";
  const diff = current - previous;
  if (Math.round(diff) === 0) return `No change ${suffix}`;
  const sign = diff > 0 ? "+" : "-";
  const magnitude =
    kind === "duration"
      ? formatDuration(Math.abs(diff))
      : formatCount(Math.abs(diff));
  return `${sign}${magnitude} ${suffix}`;
}
