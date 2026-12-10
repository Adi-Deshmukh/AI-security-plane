"use client";

import { useEffect, useRef, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * A continuous strip. The track holds two identical runs and wraps by exactly
 * one run, so the loop never seams. It drifts at a base speed and borrows the
 * page's scroll velocity, so it surges when you scroll and settles when you
 * stop. Hover or keyboard focus pauses it. Under reduced motion it is a plain
 * horizontally scrollable row.
 */
export function Marquee({
  label,
  children,
  speed = 40,
  reverse = false,
  className,
}: {
  /** Accessible name for the strip */
  label: string;
  children: ReactNode;
  /** Base drift in px per second */
  speed?: number;
  reverse?: boolean;
  className?: string;
}) {
  const viewportRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const runRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const viewport = viewportRef.current;
    const track = trackRef.current;
    const run = runRef.current;
    if (!viewport || !track || !run) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      viewport.style.overflowX = "auto";
      return;
    }

    let offset = 0;
    let boost = 0;
    let paused = false;
    let visible = true;
    let lastScroll = window.scrollY;
    let last = performance.now();
    let frame = 0;
    const direction = reverse ? 1 : -1;

    const step = (now: number) => {
      const dt = Math.min((now - last) / 1000, 0.05);
      last = now;
      const scrolled = window.scrollY - lastScroll;
      lastScroll = window.scrollY;
      // Scroll velocity decays smoothly instead of snapping back to base.
      boost += (Math.abs(scrolled) * 6 - boost) * 0.08;
      if (!paused && visible) {
        const width = run.offsetWidth;
        offset += direction * (speed + boost) * dt;
        if (width > 0) offset = ((offset % width) - width) % width;
        track.style.transform = `translate3d(${offset}px,0,0)`;
      }
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);

    const observer = new IntersectionObserver(([entry]) => {
      visible = entry?.isIntersecting ?? true;
    });
    observer.observe(viewport);

    const pause = () => (paused = true);
    const resume = () => (paused = false);
    viewport.addEventListener("pointerenter", pause);
    viewport.addEventListener("pointerleave", resume);
    viewport.addEventListener("focusin", pause);
    viewport.addEventListener("focusout", resume);

    return () => {
      cancelAnimationFrame(frame);
      observer.disconnect();
      viewport.removeEventListener("pointerenter", pause);
      viewport.removeEventListener("pointerleave", resume);
      viewport.removeEventListener("focusin", pause);
      viewport.removeEventListener("focusout", resume);
    };
  }, [speed, reverse]);

  return (
    <div
      ref={viewportRef}
      role="region"
      aria-label={label}
      className={cn("site-marquee overflow-hidden", className)}
    >
      <div ref={trackRef} className="flex w-max will-change-transform">
        <div ref={runRef} className="flex shrink-0">
          {children}
        </div>
        <div className="flex shrink-0" aria-hidden="true" inert>
          {children}
        </div>
      </div>
    </div>
  );
}
