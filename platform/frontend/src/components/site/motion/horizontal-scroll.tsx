"use client";

import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { useEffect, useRef, type ReactNode } from "react";

import { cn } from "@/lib/utils";

gsap.registerPlugin(ScrollTrigger);

/**
 * On wide screens with motion allowed, pins its section and turns vertical
 * scroll into a sideways pass over the track, with a progress hairline under
 * it. Everywhere else the track is an ordinary wrapping layout, so every panel
 * is reachable without the effect.
 */
export function HorizontalScroll({
  header,
  children,
  className,
}: {
  header: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const sectionRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const barRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const section = sectionRef.current;
    const track = trackRef.current;
    const bar = barRef.current;
    if (!section || !track || !bar) return;

    const mm = gsap.matchMedia();
    mm.add("(min-width: 1024px) and (prefers-reduced-motion: no-preference)", () => {
      section.dataset.pinned = "true";
      const distance = () => Math.max(track.scrollWidth - section.clientWidth, 0);
      gsap.to(track, {
        x: () => -distance(),
        ease: "none",
        scrollTrigger: {
          trigger: section,
          start: "top top+=64",
          end: () => `+=${distance()}`,
          pin: true,
          scrub: 0.5,
          invalidateOnRefresh: true,
          onUpdate: (self) => {
            bar.style.transform = `scaleX(${self.progress})`;
          },
        },
      });
      return () => {
        section.dataset.pinned = "false";
      };
    });
    return () => mm.revert();
  }, []);

  return (
    <div
      ref={sectionRef}
      data-pinned="false"
      className={cn("group/hs flex flex-col overflow-hidden", className)}
    >
      {header}
      <div
        ref={trackRef}
        className="grid gap-6 px-4 sm:px-6 md:grid-cols-2 group-data-[pinned=true]/hs:flex group-data-[pinned=true]/hs:w-max group-data-[pinned=true]/hs:gap-8 group-data-[pinned=true]/hs:pr-[20vw] lg:px-[max(1.5rem,calc((100vw-80rem)/2+1.5rem))]"
      >
        {children}
      </div>
      <div className="mx-auto mt-10 hidden h-px w-full max-w-7xl bg-[var(--ink-150)] px-6 group-data-[pinned=true]/hs:block">
        <div ref={barRef} className="h-px origin-left scale-x-0 bg-[var(--ink-950)]" />
      </div>
    </div>
  );
}
