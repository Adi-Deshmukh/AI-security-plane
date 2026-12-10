"use client";

import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { useEffect, useRef, useState } from "react";

import { PIPELINE_STAGES } from "@/components/site/pipeline-stages";
import { cn } from "@/lib/utils";

gsap.registerPlugin(ScrollTrigger);

/** Stages that run on the fix branch; the rest sit on main */
const FIX_LANE = new Set(["analysis", "remediation", "validation", "human"]);
const MAIN_X = 11;
const FIX_X = 43;

/** Reached-state node styles. Written out in full so Tailwind can see them. */
const REACHED_DEFAULT =
  "group-data-[reached=true]:border-[var(--ink-950)] group-data-[reached=true]:bg-[var(--ink-950)]";
const REACHED: Record<string, string> = {
  detection:
    "group-data-[reached=true]:border-[var(--status-error)] group-data-[reached=true]:bg-[var(--status-error)]",
  validation:
    "group-data-[reached=true]:border-[var(--status-ok)] group-data-[reached=true]:bg-[var(--status-ok)]",
  // The human gate stays hollow: it waits for a person, not for the scroll.
  human: "group-data-[reached=true]:border-[var(--ink-950)]",
};

/**
 * The eight stages as a vertical commit graph: main on the left, the fix
 * branch forking at detection and merging back at the pull request. Scroll
 * draws the route and fills each node as it is reached. The human gate stays
 * a hollow ring: it waits for a person, not for the scroll.
 */
export function PipelineRail({ detail = false }: { detail?: boolean }) {
  const listRef = useRef<HTMLOListElement>(null);
  const progressRef = useRef<SVGPathElement>(null);
  const [geometry, setGeometry] = useState<{ d: string; height: number } | null>(null);

  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    const measure = () => {
      const items = Array.from(list.querySelectorAll<HTMLElement>("[data-stage]"));
      const points = items.map((item) => ({
        y: item.offsetTop + 14,
        fix: FIX_LANE.has(item.dataset.stage ?? ""),
      }));
      if (points.length === 0) return;
      let d = `M ${MAIN_X} 0`;
      let prevFix = false;
      for (const p of points) {
        const x = p.fix ? FIX_X : MAIN_X;
        if (p.fix !== prevFix) {
          const fromX = prevFix ? FIX_X : MAIN_X;
          d += ` L ${fromX} ${p.y - 56} C ${fromX} ${p.y - 24}, ${x} ${p.y - 32}, ${x} ${p.y}`;
        } else {
          d += ` L ${x} ${p.y}`;
        }
        prevFix = p.fix;
      }
      d += ` L ${MAIN_X} ${list.offsetHeight}`;
      setGeometry({ d, height: list.offsetHeight });
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(list);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const list = listRef.current;
    const path = progressRef.current;
    if (!list || !path || !geometry) return;
    const items = Array.from(list.querySelectorAll<HTMLElement>("[data-stage]"));
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      items.forEach((item) => (item.dataset.reached = "true"));
      return;
    }
    const length = path.getTotalLength();
    path.style.strokeDasharray = `${length}`;
    path.style.strokeDashoffset = `${length}`;

    const ctx = gsap.context(() => {
      gsap.to(path, {
        strokeDashoffset: 0,
        ease: "none",
        scrollTrigger: { trigger: list, start: "top 65%", end: "bottom 65%", scrub: 0.4 },
      });
      items.forEach((item) => {
        ScrollTrigger.create({
          trigger: item,
          start: "top 65%",
          onEnter: () => (item.dataset.reached = "true"),
          onLeaveBack: () => (item.dataset.reached = "false"),
        });
      });
    }, list);
    return () => ctx.revert();
  }, [geometry]);

  return (
    <div className="relative">
      {geometry && (
        <svg
          aria-hidden="true"
          className="pointer-events-none absolute top-0 left-0"
          width={FIX_X + 12}
          height={geometry.height}
        >
          <line
            x1={MAIN_X}
            y1={0}
            x2={MAIN_X}
            y2={geometry.height}
            stroke="var(--ink-200)"
            strokeWidth="2"
          />
          <path d={geometry.d} fill="none" stroke="var(--ink-200)" strokeWidth="2" />
          <path
            ref={progressRef}
            d={geometry.d}
            fill="none"
            stroke="var(--ink-950)"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
        </svg>
      )}
      <ol ref={listRef} className="relative flex flex-col">
        {PIPELINE_STAGES.map((stage, index) => {
          const fix = FIX_LANE.has(stage.id);
          return (
            <li
              key={stage.id}
              data-stage={stage.id}
              data-reached="false"
              className={cn(
                "group relative grid grid-cols-[1fr] gap-1.5 pb-12 last:pb-0",
                fix ? "pl-[76px]" : "pl-11",
              )}
            >
              <span
                aria-hidden="true"
                className={cn(
                  "absolute top-[7px] size-3.5 -translate-x-1/2 rounded-full border-2 border-[var(--ink-300)] bg-[var(--ink-50)] transition-[background-color,border-color,transform] duration-300 ease-[var(--site-ease-out)] group-data-[reached=true]:scale-110",
                  fix ? "left-[43px]" : "left-[11px]",
                  REACHED[stage.id] ?? REACHED_DEFAULT,
                )}
              />
              <span className="site-data text-xs text-muted-foreground">
                {String(index + 1).padStart(2, "0")} · {fix ? "fix branch" : "main"}
              </span>
              <h3 className="text-lg leading-7 font-medium">{stage.title}</h3>
              <p className="max-w-xl text-[15px] leading-6 text-muted-foreground">
                {detail ? stage.detail : stage.summary}
              </p>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
