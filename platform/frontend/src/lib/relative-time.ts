import { useEffect, useState } from "react";

const UNITS: Array<[Intl.RelativeTimeFormatUnit, number]> = [
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
  ["second", 1],
];

const formatter = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

export function formatRelative(then: number, now: number): string {
  const diffSeconds = Math.round((then - now) / 1000);
  for (const [unit, size] of UNITS) {
    if (Math.abs(diffSeconds) >= size || unit === "second") {
      return formatter.format(Math.round(diffSeconds / size), unit);
    }
  }
  return formatter.format(0, "second");
}

/** Current time, refreshed on an interval, for relative-time labels. */
export function useNow(intervalMs = 15_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

/** An absolute timestamp for display: "10 Dec 2026, 12:32 pm" in the viewer's locale. */
export function formatTimestamp(value: string | number | Date): string {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
