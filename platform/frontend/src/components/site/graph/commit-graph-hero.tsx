"use client";

import { gsap } from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";

import { LogTicker } from "@/components/site/log-ticker";
import { cn } from "@/lib/utils";

import {
  BRANCH_NAME,
  GRAPH_NODES,
  LABEL_META,
  branchDrawFor,
  type GraphNode,
} from "./graph-data";

const FIX_NODE_IDS = GRAPH_NODES.filter((n) => n.lane === "fix").map((n) => n.id);
import { GraphFallback } from "./graph-fallback";
import type { GraphScene } from "./graph-scene";

gsap.registerPlugin(ScrollTrigger);

type Mode = "pending" | "3d" | "static";

const DOT: Record<GraphNode["kind"], string> = {
  commit: "bg-[var(--ink-800)]",
  finding: "bg-[var(--status-error)]",
  proposal: "bg-[var(--ink-950)]",
  passed: "bg-[var(--status-ok)]",
  neutral: "border-2 border-[var(--ink-400)] bg-transparent",
  merge: "border-2 border-[var(--ink-950)] bg-transparent",
};

function supportsWebGL(): boolean {
  try {
    const probe = document.createElement("canvas");
    return Boolean(probe.getContext("webgl2") ?? probe.getContext("webgl"));
  } catch {
    return false;
  }
}

// The environment decides the mode once per page load; the server renders
// "pending" so markup never depends on window.
let detectedMode: Mode | null = null;
const subscribeNoop = () => () => {};
const readMode = (): Mode => {
  detectedMode ??=
    !window.matchMedia("(prefers-reduced-motion: reduce)").matches && supportsWebGL()
      ? "3d"
      : "static";
  return detectedMode;
};
const readServerMode = (): Mode => "pending";

/** Primary action, shared by the hero and the close */
export function GetStartedLink({ className }: { className?: string }) {
  return (
    <Link
      href="/login"
      className={cn(
        "group inline-flex h-12 items-center gap-2 rounded-[10px] bg-[var(--ink-950)] px-5 text-[15px] font-medium text-[var(--ink-50)] transition-[background-color,transform] duration-200 ease-[var(--site-ease-out)] hover:bg-[var(--ink-800)] active:scale-[0.98]",
        className,
      )}
    >
      Get started
      <ArrowRight
        aria-hidden="true"
        className="size-4 transition-transform duration-200 ease-[var(--site-ease-out)] group-hover:translate-x-0.5"
      />
    </Link>
  );
}

function HeroCopy({ children }: { children?: ReactNode }) {
  return (
    <div className="relative z-10 flex max-w-4xl flex-col gap-6">
      <h1
        id="hero-heading"
        className="site-enter max-w-[15ch] text-[2.75rem] leading-[1.02] font-medium tracking-[-0.035em] text-balance sm:text-6xl lg:max-w-[20ch] lg:text-[4.25rem]"
      >
        Secure your code. Automate the path to remediation.
      </h1>
      <p
        className="site-enter max-w-md text-lg leading-7 text-muted-foreground"
        style={{ animationDelay: "90ms" }}
      >
        Scan your GitHub repositories, let a model propose a fix for each finding, check it in a
        disposable container, and open the pull request only when you approve it.
      </p>
      <div
        className="site-enter flex flex-wrap items-center gap-x-6 gap-y-3"
        style={{ animationDelay: "180ms" }}
      >
        <GetStartedLink />
        <Link
          href="/product/how-it-works"
          className="inline-flex min-h-11 items-center text-[15px] font-medium underline decoration-[var(--ink-300)] transition-colors duration-200 hover:decoration-[var(--ink-950)]"
        >
          Explore the platform
        </Link>
      </div>
      {children}
    </div>
  );
}

/**
 * First viewport: the product's mechanism as a 3D commit graph. A finding
 * forks off main; scroll draws the fix branch commit by commit; the merge
 * stays a hollow ring because only you can close it.
 */
export function CommitGraphHero() {
  const sectionRef = useRef<HTMLElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const labelRefs = useRef(new Map<string, HTMLDivElement>());
  const detected = useSyncExternalStore(subscribeNoop, readMode, readServerMode);
  // Set only from async failure paths (scene creation or chunk load failed).
  const [failed, setFailed] = useState(false);
  const mode: Mode = failed ? "static" : detected;
  const setMode = (next: Mode) => setFailed(next === "static");

  useEffect(() => {
    if (mode !== "3d") return;
    const canvas = canvasRef.current;
    const stage = stageRef.current;
    const section = sectionRef.current;
    if (!canvas || !stage || !section) return;

    let scene: GraphScene | null = null;
    let cancelled = false;
    const cleanups: (() => void)[] = [];

    import("./graph-scene")
      .then(({ createGraphScene }) => {
        if (cancelled) return;
        try {
          scene = createGraphScene(canvas);
        } catch {
          setMode("static");
          return;
        }
        const s = scene;

        const narrow = () => stage.clientWidth < 768;
        // Labels hang below their node; keep them clear of the log ticker at the fold.
        const LABEL_FLOOR = 128;
        s.onFrame(() => {
          const maxY = stage.clientHeight - LABEL_FLOOR;
          for (const p of s.projected()) {
            const el = labelRefs.current.get(p.id);
            if (!el) continue;
            el.style.transform = `translate3d(${p.x}px, ${Math.min(p.y, maxY)}px, 0)`;
            el.dataset.reached = String(p.reached);
          }
        });

        const resize = () => s.resize(stage.clientWidth, stage.clientHeight);
        const ro = new ResizeObserver(resize);
        ro.observe(stage);
        resize();
        cleanups.push(() => ro.disconnect());

        // A short lead-in on load starts the fork; scroll takes over from there.
        const intro = { draw: 0 };
        let scrollDraw = 0;
        const apply = () => s.setDraw(Math.max(intro.draw, scrollDraw));
        const introTween = gsap.to(intro, {
          draw: 0.08,
          duration: 1.6,
          delay: 0.5,
          ease: "power3.out",
          onUpdate: apply,
        });
        const trigger = ScrollTrigger.create({
          trigger: section,
          start: "top top",
          end: "bottom bottom",
          onUpdate: (self) => {
            scrollDraw = branchDrawFor(self.progress);
            apply();
          },
        });
        cleanups.push(() => {
          introTween.kill();
          trigger.kill();
        });

        const onPointer = (event: PointerEvent) => {
          if (narrow()) return;
          const rect = stage.getBoundingClientRect();
          s.setPointer(
            ((event.clientX - rect.left) / rect.width) * 2 - 1,
            ((event.clientY - rect.top) / rect.height) * 2 - 1,
          );
        };
        window.addEventListener("pointermove", onPointer, { passive: true });
        cleanups.push(() => window.removeEventListener("pointermove", onPointer));
      })
      .catch(() => setMode("static"));

    return () => {
      cancelled = true;
      cleanups.forEach((fn) => fn());
      scene?.dispose();
    };
  }, [mode]);

  const description = (
    <ol className="sr-only">
      {GRAPH_NODES.map((node) => (
        <li key={node.id}>
          {node.title}: {node.meta}
        </li>
      ))}
    </ol>
  );

  if (mode === "static") {
    return (
      <section aria-labelledby="hero-heading" className="border-b">
        <div className="mx-auto w-full max-w-7xl px-4 pt-16 pb-10 sm:px-6 lg:pt-24">
          <HeroCopy />
          <figure className="mt-14 flex flex-col gap-3">
            <GraphFallback />
            <figcaption className="text-xs text-muted-foreground">
              Example data · branch <span className="site-data">{BRANCH_NAME}</span>
            </figcaption>
          </figure>
        </div>
        <LogTicker />
      </section>
    );
  }

  return (
    <section
      ref={sectionRef}
      aria-labelledby="hero-heading"
      className="relative h-[190svh] border-b"
    >
      <div
        ref={stageRef}
        className="sticky top-16 flex h-[calc(100svh-4rem)] flex-col overflow-hidden"
      >
        <canvas
          ref={canvasRef}
          aria-hidden="true"
          className="absolute inset-0 size-full"
          data-testid="commit-graph"
        />

        <div aria-hidden="true" className="pointer-events-none absolute inset-0">
          {GRAPH_NODES.map((node) => {
            const below = node.lane === "fix";
            // Fix-lane nodes sit close together: alternate their labels in two rows.
            const lowered = below && FIX_NODE_IDS.indexOf(node.id) % 2 === 1;
            const secondary = node.id === "scope" || node.id === "rescan" || node.id === "repo";
            return (
              <div
                key={node.id}
                ref={(el) => {
                  if (el) labelRefs.current.set(node.id, el);
                  else labelRefs.current.delete(node.id);
                }}
                data-reached="pending"
                className={cn(
                  "group/label absolute top-0 left-0 opacity-0 transition-opacity duration-500 ease-[var(--site-ease-out)] data-[reached=false]:opacity-35 data-[reached=true]:opacity-100",
                  secondary && "max-md:hidden",
                )}
              >
                <div
                  className={cn(
                    "absolute left-0 flex -translate-x-1/2 flex-col items-center",
                    below ? "top-6" : "bottom-6 flex-col-reverse",
                  )}
                >
                  <span
                    className={cn("w-px bg-[var(--ink-300)]", lowered ? "h-7" : "h-3")}
                  />
                  <span className="mt-1 mb-1 flex items-center gap-1.5 rounded-md bg-[var(--ink-50)]/85 px-2 py-1 whitespace-nowrap">
                    <span className={cn("size-2 shrink-0 rounded-full", DOT[node.kind])} />
                    <span className="text-[13px] leading-4 font-medium">{node.title}</span>
                    {LABEL_META.has(node.id) && (
                      <span className="site-data hidden text-xs leading-4 text-muted-foreground sm:inline">
                        {node.meta}
                      </span>
                    )}
                  </span>
                </div>
              </div>
            );
          })}
        </div>

        <div className="relative mx-auto w-full max-w-7xl flex-1 px-4 pt-12 sm:px-6 lg:pt-20">
          <HeroCopy>{description}</HeroCopy>
        </div>

        <p className="pointer-events-none absolute inset-x-0 top-4 mx-auto w-full max-w-7xl px-4 text-right text-xs text-muted-foreground sm:px-6">
          Example data · branch <span className="site-data">{BRANCH_NAME}</span>
        </p>
        <LogTicker />
      </div>
    </section>
  );
}
