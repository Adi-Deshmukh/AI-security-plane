import type { ReactNode } from "react";

import { GetStartedLink } from "@/components/site/graph/commit-graph-hero";
import { Parallax } from "@/components/site/motion/parallax";
import { cn } from "@/lib/utils";

/**
 * Shared building blocks for the inner product pages, in the commit-graph
 * world: a title set beside a short main-line rail, sections with generous
 * rhythm, and principle lists whose markers are graph nodes.
 */

export function PageHero({
  id,
  title,
  lede,
  children,
}: {
  id: string;
  title: string;
  lede: string;
  children?: ReactNode;
}) {
  return (
    <section aria-labelledby={id} className="relative overflow-hidden border-b">
      <div className="mx-auto grid w-full max-w-7xl gap-6 px-4 pt-20 pb-20 sm:px-6 lg:grid-cols-12 lg:pt-28 lg:pb-28">
        <div className="relative flex flex-col gap-6 lg:col-span-9">
          <h1
            id={id}
            className="site-enter max-w-4xl text-[2.75rem] leading-[1.02] font-medium tracking-[-0.035em] text-balance sm:text-6xl lg:text-7xl"
          >
            {title}
          </h1>
          <p
            className="site-enter max-w-2xl text-lg leading-7 text-muted-foreground"
            style={{ animationDelay: "90ms" }}
          >
            {lede}
          </p>
          {children}
        </div>
        <Parallax speed={-90} className="pointer-events-none hidden lg:col-span-3 lg:block">
          <svg viewBox="0 0 120 220" aria-hidden="true" className="ml-auto h-56 w-auto">
            <path d="M30 0v220" stroke="var(--ink-950)" strokeWidth="3" />
            <path
              d="M30 60c0 30 60 20 60 50s-60 20-60 50"
              fill="none"
              stroke="var(--ink-950)"
              strokeWidth="3"
            />
            <circle cx="30" cy="40" r="8" fill="var(--ink-950)" />
            <circle cx="90" cy="110" r="8" fill="var(--status-ok)" />
            <circle cx="30" cy="180" r="11" fill="var(--ink-50)" stroke="var(--ink-950)" strokeWidth="4" />
          </svg>
        </Parallax>
      </div>
    </section>
  );
}

export function PageSection({
  id,
  heading,
  children,
  tinted = false,
}: {
  id: string;
  heading: string;
  children: ReactNode;
  tinted?: boolean;
}) {
  return (
    <section
      id={id}
      aria-labelledby={`${id}-heading`}
      className={cn("scroll-mt-20 border-b", tinted && "bg-card")}
    >
      <div className="mx-auto grid w-full max-w-7xl gap-12 px-4 py-24 sm:px-6 lg:grid-cols-12 lg:py-28">
        <div className="lg:col-span-4">
          <h2
            id={`${id}-heading`}
            className="text-3xl leading-[1.1] font-medium tracking-[-0.025em] text-balance lg:sticky lg:top-28 lg:text-4xl"
          >
            {heading}
          </h2>
        </div>
        <div className="lg:col-span-8">{children}</div>
      </div>
    </section>
  );
}

export interface Principle {
  heading: string;
  body: string;
  points: string[];
}

/** Principles as commits on a rail: each heading is a node on main. */
export function PrincipleList({ principles }: { principles: Principle[] }) {
  return (
    <ol className="relative flex flex-col border-l-2 border-[var(--ink-200)] pl-8">
      {principles.map((principle) => (
        <li key={principle.heading} className="relative flex flex-col gap-4 pb-14 last:pb-0">
          <span
            aria-hidden="true"
            className="absolute top-2 -left-[calc(2rem+7px)] size-3 rounded-full bg-[var(--ink-950)]"
          />
          <h3 className="text-xl leading-7 font-medium">{principle.heading}</h3>
          <p className="max-w-2xl text-base leading-7 text-muted-foreground">{principle.body}</p>
          <ul className="flex flex-col gap-2.5">
            {principle.points.map((point) => (
              <li key={point} className="flex gap-3 text-[15px] leading-6">
                <span
                  aria-hidden="true"
                  className="mt-2.5 h-px w-4 shrink-0 bg-[var(--ink-400)]"
                />
                <span className="max-w-2xl text-muted-foreground">{point}</span>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}

export function PageClose({ id, heading }: { id: string; heading: string }) {
  return (
    <section aria-labelledby={id}>
      <div className="mx-auto flex w-full max-w-7xl flex-col items-start gap-8 px-4 py-24 sm:px-6 lg:py-32">
        <h2
          id={id}
          className="max-w-3xl text-4xl leading-[1.05] font-medium tracking-[-0.03em] text-balance sm:text-5xl"
        >
          {heading}
        </h2>
        <GetStartedLink />
      </div>
    </section>
  );
}
