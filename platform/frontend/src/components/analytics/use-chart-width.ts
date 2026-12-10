"use client";

import { useEffect, useRef, useState, type RefObject } from "react";

export const FALLBACK_CHART_WIDTH = 640;

/** Observe an element's content width; falls back to 640 where ResizeObserver is missing (jsdom). */
export function useChartWidth<T extends HTMLElement>(): [
  RefObject<T | null>,
  number,
] {
  const ref = useRef<T | null>(null);
  const [width, setWidth] = useState(FALLBACK_CHART_WIDTH);

  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const next = entries[0]?.contentRect.width;
      if (next && next > 0) setWidth(Math.floor(next));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return [ref, width];
}
