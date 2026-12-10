import { GitPullRequest } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { CommitGraphHero, GetStartedLink } from "@/components/site/graph/commit-graph-hero";
import { ProductDemo } from "@/components/site/demo/product-demo";
import { FitStrip } from "@/components/site/fit-strip";
import { HorizontalScroll } from "@/components/site/motion/horizontal-scroll";
import { Parallax } from "@/components/site/motion/parallax";
import { PipelineRail } from "@/components/site/pipeline-rail";
import { VerdictChip } from "@/components/site/verdict-chip";
import { cn } from "@/lib/utils";

const PROBLEMS = [
  {
    title: "Fragmented tooling",
    body: "Scanners, trackers, and chat threads each hold a piece of the truth. Nobody owns the path from alert to fix.",
  },
  {
    title: "Alert fatigue",
    body: "Findings arrive without evidence or context, so teams triage by interruption instead of by risk.",
  },
  {
    title: "Manual remediation",
    body: "Reproduction, patching, and re-checking fall on whoever is free, usually the person who least needs another task.",
  },
  {
    title: "Slow resolution",
    body: "Weeks pass between a finding and a shipped fix, while the vulnerable code stays live.",
  },
] as const;

function MockShell({ children }: { children: ReactNode }) {
  return (
    <div
      aria-hidden="true"
      className="flex h-56 flex-col justify-center gap-2.5 overflow-hidden rounded-[14px] border bg-[var(--ink-100)] p-4"
    >
      {children}
    </div>
  );
}

function MockRow({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        "flex items-center justify-between gap-3 rounded-[10px] border bg-card px-3 py-2.5 shadow-[0_1px_2px_rgba(23,23,22,0.05)]",
        className,
      )}
    >
      {children}
    </div>
  );
}

function Dot({ className }: { className: string }) {
  return <span className={cn("size-2 shrink-0 rounded-full", className)} />;
}

const CAPABILITIES: { title: string; body: string; visual: ReactNode }[] = [
  {
    title: "Connect and sync repositories",
    body: "Validate a GitHub token, discover repositories, and keep them in sync from one list. No code executes to connect them.",
    visual: (
      <MockShell>
        {["octocat/web-store", "octocat/api-service", "octocat/billing-worker"].map((repo) => (
          <MockRow key={repo}>
            <span className="site-data truncate text-xs">{repo}</span>
            <span className="inline-flex shrink-0 items-center gap-1.5 text-xs text-status-ok">
              <Dot className="bg-status-ok" />
              Synced
            </span>
          </MockRow>
        ))}
      </MockShell>
    ),
  },
  {
    title: "Scan on demand, incrementally from CI",
    body: "Run a full scan when you need one. Install the CI workflow and pushes trigger incremental scans of what changed.",
    visual: (
      <MockShell>
        <MockRow>
          <span className="inline-flex items-center gap-2 text-xs">
            <Dot className="site-pulse-dot bg-[var(--ink-950)]" />
            Full scan running
          </span>
          <span className="rounded-[6px] border px-2 py-0.5 text-xs text-muted-foreground">
            Cancel
          </span>
        </MockRow>
        <div className="h-1.5 overflow-hidden rounded-full bg-[var(--ink-200)]">
          <div className="h-full w-2/3 rounded-full bg-[var(--ink-950)]" />
        </div>
        <p className="site-data px-1 text-xs text-muted-foreground">1,284 files · pattern rules</p>
      </MockShell>
    ),
  },
  {
    title: "Triage findings with their evidence",
    body: "Every finding carries severity, category, and the exact lines it cites. Filter by repo or severity, ignore noise with a reason.",
    visual: (
      <MockShell>
        {[
          { file: "checkout.ts:142", tag: "CWE-89", dot: "bg-severity-high" },
          { file: "config.ts:8", tag: "Secret", dot: "bg-severity-critical" },
          { file: "upload.ts:57", tag: "CWE-73", dot: "bg-severity-medium" },
        ].map((row) => (
          <MockRow key={row.file}>
            <span className="inline-flex min-w-0 items-center gap-2 text-xs">
              <Dot className={row.dot} />
              <span className="site-data truncate">{row.file}</span>
            </span>
            <span className="site-data shrink-0 text-xs text-muted-foreground">{row.tag}</span>
          </MockRow>
        ))}
      </MockShell>
    ),
  },
  {
    title: "Generate a remediation proposal",
    body: "The model proposes replacement text for one file. The platform, never the model, builds the diff you review.",
    visual: (
      <MockShell>
        <div className="site-data overflow-hidden rounded-[10px] border bg-card py-1.5 text-xs leading-6">
          <p className="bg-[var(--site-diff-del-bg)] px-3 whitespace-nowrap">
            - query(&quot;...email = &apos;&quot; + req.params.email + &apos;&quot;)
          </p>
          <p className="bg-[var(--site-diff-add-bg)] px-3 whitespace-nowrap">
            + query(&quot;...email = $1&quot;, [req.params.email])
          </p>
        </div>
        <p className="px-1 text-xs text-muted-foreground">
          Single-file proposal · platform-built diff
        </p>
      </MockShell>
    ),
  },
  {
    title: "Validate before you are asked to trust it",
    body: "Scope guards and a static re-scan check the patched content. Each verdict says what ran, and what did not.",
    visual: (
      <MockShell>
        <MockRow>
          <span className="text-xs">Scope guard</span>
          <VerdictChip verdict="PASSED" />
        </MockRow>
        <MockRow>
          <span className="text-xs">Static re-scan</span>
          <VerdictChip verdict="PASSED" />
        </MockRow>
        <MockRow>
          <span className="text-xs">Test execution</span>
          <VerdictChip verdict="NOT_APPLICABLE" />
        </MockRow>
      </MockShell>
    ),
  },
  {
    title: "Publish a pull request, merge on your click",
    body: "Accepted fixes publish on their own branch with checks attached. Merging verifies the head SHA, and waits for you.",
    visual: (
      <MockShell>
        <MockRow>
          <span className="inline-flex min-w-0 items-center gap-2 text-xs">
            <GitPullRequest aria-hidden="true" className="size-3.5 shrink-0 text-status-ok" />
            <span className="site-data truncate">aiscp/fix-a1b2c3d4-a1</span>
          </span>
          <span className="shrink-0 text-xs text-muted-foreground">Ready for review</span>
        </MockRow>
        <div className="flex gap-2 px-1">
          <span className="inline-flex h-8 items-center rounded-[8px] bg-[var(--ink-950)] px-3 text-xs font-medium text-[var(--ink-50)]">
            Merge
          </span>
          <span className="inline-flex h-8 items-center rounded-[8px] border bg-card px-3 text-xs text-muted-foreground">
            View on GitHub
          </span>
        </div>
      </MockShell>
    ),
  },
];

const ARCH_NODES = [
  { title: "GitHub repository", detail: "Code at a commit, read as data", solid: false },
  { title: "AI Security Plane", detail: "API · workers · PostgreSQL", solid: true },
  { title: "Pull request", detail: "Opened for your review", solid: false },
] as const;

function SectionHeading({ id, children }: { id: string; children: ReactNode }) {
  return (
    <h2
      id={id}
      className="max-w-3xl text-4xl leading-[1.05] font-medium tracking-[-0.03em] text-balance sm:text-5xl"
    >
      {children}
    </h2>
  );
}

export default function ProductPage() {
  return (
    <>
      <CommitGraphHero />

      <FitStrip />

      {/* Problem */}
      <section aria-labelledby="problem-heading" className="border-b">
        <div className="mx-auto grid w-full max-w-7xl gap-14 px-4 py-24 sm:px-6 lg:grid-cols-12 lg:py-32">
          <div className="lg:col-span-5">
            <Parallax speed={60}>
              <SectionHeading id="problem-heading">
                Security work is scattered. Remediation is slow
              </SectionHeading>
            </Parallax>
          </div>
          <ul className="flex flex-col lg:col-span-7">
            {PROBLEMS.map((problem) => (
              <li
                key={problem.title}
                className="grid gap-2 border-t py-7 first:border-t-0 first:pt-0 sm:grid-cols-[13rem_1fr] sm:gap-8"
              >
                <h3 className="flex items-center gap-3 text-lg leading-7 font-medium">
                  <span
                    aria-hidden="true"
                    className="size-2.5 shrink-0 rounded-full border-2 border-[var(--ink-400)]"
                  />
                  {problem.title}
                </h3>
                <p className="text-[15px] leading-7 text-muted-foreground">{problem.body}</p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      {/* Workflow: the eight stages as a graph */}
      <section aria-labelledby="workflow-heading" className="border-b bg-card">
        <div className="mx-auto grid w-full max-w-7xl gap-14 px-4 py-24 sm:px-6 lg:grid-cols-12 lg:py-32">
          <div className="lg:col-span-5">
            <div className="flex flex-col gap-6 lg:sticky lg:top-32">
              <SectionHeading id="workflow-heading">
                One pipeline, from detection to merge
              </SectionHeading>
              <p className="max-w-md text-lg leading-7 text-muted-foreground">
                Eight stages in one dashboard. The model proposes; deterministic checks and your
                review decide. The fix travels on its own branch and only rejoins main through
                you.
              </p>
              <Link
                href="/product/how-it-works"
                className="inline-flex min-h-11 w-fit items-center text-[15px] font-medium underline decoration-[var(--ink-300)] transition-colors duration-200 hover:decoration-[var(--ink-950)]"
              >
                Read every stage in detail
              </Link>
            </div>
          </div>
          <div className="lg:col-span-6 lg:col-start-7">
            <PipelineRail />
          </div>
        </div>
      </section>

      <ProductDemo />

      {/* Capabilities: a sideways pass over the real surfaces */}
      <section aria-labelledby="capabilities-heading" className="border-b">
        <HorizontalScroll
          className="py-24 lg:py-28"
          header={
            <div className="mx-auto flex w-full max-w-7xl flex-col gap-5 px-4 pb-14 sm:px-6 lg:flex-row lg:items-end lg:justify-between">
              <SectionHeading id="capabilities-heading">
                Capabilities, in the interface they live in
              </SectionHeading>
              <p className="max-w-sm text-[15px] leading-6 text-muted-foreground">
                Not a feature list. The actual surfaces you work in, from connecting a repository
                to merging its fix.
              </p>
            </div>
          }
        >
          {CAPABILITIES.map((capability, index) => (
            <article
              key={capability.title}
              className="flex flex-col gap-5 lg:w-[26rem] lg:shrink-0"
            >
              {capability.visual}
              <div className="flex flex-col gap-2">
                <span className="site-data text-xs text-muted-foreground">
                  {String(index + 1).padStart(2, "0")} / {String(CAPABILITIES.length).padStart(2, "0")}
                </span>
                <h3 className="text-lg leading-7 font-medium">{capability.title}</h3>
                <p className="text-[15px] leading-6 text-muted-foreground">{capability.body}</p>
              </div>
            </article>
          ))}
        </HorizontalScroll>
      </section>

      {/* Architecture teaser */}
      <section aria-labelledby="architecture-heading" className="border-b bg-card">
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-14 px-4 py-24 sm:px-6 lg:py-32">
          <div className="flex flex-col gap-5">
            <SectionHeading id="architecture-heading">A control plane, not a pile of bots</SectionHeading>
            <p className="max-w-2xl text-lg leading-7 text-muted-foreground">
              One deterministic orchestrator owns every state transition. The model only ever
              proposes. Credentials, diffs, and merges stay with the platform and with you.
            </p>
          </div>
          <div aria-hidden="true" className="relative">
            <div className="absolute top-[11px] right-0 left-0 hidden h-0.5 bg-[var(--ink-950)] md:block" />
            <ol className="relative grid gap-10 md:grid-cols-3">
              {ARCH_NODES.map((node) => (
                <li key={node.title} className="flex flex-col gap-4">
                  <span
                    className={cn(
                      "size-6 rounded-full border-[3px] border-[var(--ink-950)]",
                      node.solid ? "bg-[var(--ink-950)]" : "bg-card",
                    )}
                  />
                  <div className="flex flex-col gap-1">
                    <span className="text-xl leading-7 font-medium">{node.title}</span>
                    <span className="text-[15px] text-muted-foreground">{node.detail}</span>
                  </div>
                </li>
              ))}
            </ol>
          </div>
          <Link
            href="/product/architecture"
            className="inline-flex h-11 w-fit items-center rounded-[10px] border border-[var(--ink-300)] px-4 text-[15px] font-medium transition-colors duration-200 hover:border-[var(--ink-950)]"
          >
            Read the architecture
          </Link>
        </div>
      </section>

      {/* Close: the merge ring the hero left open */}
      <section aria-labelledby="close-heading" className="overflow-hidden">
        <div className="relative mx-auto flex w-full max-w-7xl flex-col items-start gap-8 px-4 py-28 sm:px-6 lg:py-40">
          <Parallax
            speed={-60}
            className="pointer-events-none absolute top-1/2 right-8 hidden -translate-y-1/2 lg:block"
          >
            <span
              aria-hidden="true"
              className="block size-[16rem] rounded-full border-[3px] border-[var(--ink-950)]"
            />
          </Parallax>
          <h2
            id="close-heading"
            className="relative max-w-3xl text-5xl leading-[1.02] font-medium tracking-[-0.035em] text-balance sm:text-6xl lg:text-7xl"
          >
            Secure your code. Automate the path to remediation.
          </h2>
          <p className="relative max-w-lg text-lg leading-7 text-muted-foreground">
            Connect a repository and run your first scan. Proposals are validated
            deterministically, and nothing merges without you.
          </p>
          <GetStartedLink className="relative" />
        </div>
      </section>
    </>
  );
}
