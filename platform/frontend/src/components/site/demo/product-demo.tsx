"use client";

import {
  Bot,
  CircleCheck,
  FileCode,
  Folder,
  GitPullRequest,
  Lock,
  Pause,
  Play,
  RotateCcw,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { CodeLines, HighlightedLine } from "@/components/site/demo/code-highlight";
import {
  DEMO_FILES,
  DEMO_STEP_STATUS,
  DEMO_STEPS,
  type DemoFile,
  type DemoFinding,
  type DemoSeverity,
} from "@/components/site/demo/demo-data";
import { VerdictChip } from "@/components/site/verdict-chip";
import { buttonVariants } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type CodeMode = "original" | "proposed" | "diff";

const LAST_STEP = DEMO_STEPS.length - 1;
const STEP_MS = 2800;

const SEVERITY_CLASSES: Record<DemoSeverity, { chip: string; dot: string }> = {
  high: {
    chip: "text-severity-high border-[color-mix(in_oklch,var(--severity-high)_35%,transparent)] bg-[color-mix(in_oklch,var(--severity-high)_12%,transparent)]",
    dot: "bg-severity-high",
  },
  medium: {
    chip: "text-severity-medium border-[color-mix(in_oklch,var(--severity-medium)_35%,transparent)] bg-[color-mix(in_oklch,var(--severity-medium)_12%,transparent)]",
    dot: "bg-severity-medium",
  },
  low: {
    chip: "text-severity-low border-[color-mix(in_oklch,var(--severity-low)_35%,transparent)] bg-[color-mix(in_oklch,var(--severity-low)_12%,transparent)]",
    dot: "bg-severity-low",
  },
};

export function ProductDemo() {
  const [fileId, setFileId] = useState("authentication");
  const [findingId, setFindingId] = useState("f-sql-injection");
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [modeOverride, setModeOverride] = useState<CodeMode | null>(null);
  const [dismissed, setDismissed] = useState(false);

  const stepRef = useRef(0);
  useEffect(() => {
    stepRef.current = step;
  }, [step]);

  // Reduced motion: start paused, the visitor drives every step manually.
  useEffect(() => {
    const raf = window.requestAnimationFrame(() => {
      if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) setPlaying(false);
    });
    return () => window.cancelAnimationFrame(raf);
  }, []);

  useEffect(() => {
    if (!playing) return undefined;
    const id = window.setInterval(() => {
      if (stepRef.current >= LAST_STEP) {
        setPlaying(false);
        return;
      }
      setStep((prev) => Math.min(prev + 1, LAST_STEP));
    }, STEP_MS);
    return () => window.clearInterval(id);
  }, [playing]);

  const selectedFile = DEMO_FILES.find((f) => f.id === fileId) ?? DEMO_FILES[0]!;
  const selectedFinding: DemoFinding | null =
    selectedFile.findings.find((f) => f.id === findingId) ?? selectedFile.findings[0] ?? null;
  const effectiveMode: CodeMode =
    modeOverride ?? (step >= 5 ? "diff" : step === 4 ? "proposed" : "original");
  const hasFailed = selectedFinding?.proposal.checks.some((c) => c.verdict === "FAILED") ?? false;
  const showFindings = step >= 2;
  const vulnerableFileId = DEMO_FILES.find((f) => f.findings[0]?.severity === "high")?.id;

  const pauseAt = (minStep: number) => {
    setPlaying(false);
    setStep((prev) => Math.max(prev, minStep));
  };
  const selectFile = (file: DemoFile) => {
    setFileId(file.id);
    setFindingId(file.findings[0]?.id ?? "");
    setDismissed(false);
    setModeOverride(null);
    pauseAt(2);
  };
  const selectFinding = (finding: DemoFinding) => {
    setFindingId(finding.id);
    setDismissed(false);
    setModeOverride(null);
    pauseAt(3);
  };
  const replay = () => {
    setFileId("authentication");
    setFindingId("f-sql-injection");
    setDismissed(false);
    setModeOverride(null);
    setStep(0);
    // Reduced motion: replay resets to the first step but stays paused —
    // the visitor drives every step manually (matches the initial mount).
    setPlaying(!window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  };

  const folders = [...new Set(DEMO_FILES.map((f) => f.folder))];
  const codeHighlightLine =
    step >= 1 && selectedFinding
      ? step >= 2
        ? selectedFinding.line
        : (selectedFile.findings[0]?.line ?? null)
      : null;

  return (
    <section aria-labelledby="demo-heading" className="border-b">
      <div className="mx-auto flex w-full max-w-7xl flex-col gap-8 px-4 py-14 sm:px-6 lg:py-20">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex max-w-2xl flex-col gap-3">
            <h2 id="demo-heading" className="text-3xl leading-9 font-medium tracking-tight">
              Walk the full path, hands on
            </h2>
            <p className="text-base leading-7 text-muted-foreground">
              Open the example repository, watch the scanner flag a file, inspect the finding, and
              take the fix through validation to your own decision. Click anything — files,
              findings, stages.
            </p>
          </div>
          <span className="rounded border border-[var(--site-accent)] px-2.5 py-1 text-xs text-[var(--site-accent-bright)]">
            Demonstration data — not a live scan
          </span>
        </div>

        <div className="overflow-hidden rounded-2xl border bg-card/40 shadow-[0_12px_32px_-16px_rgba(23,23,22,0.16)]">
          {/* Shell header: demo status + transport controls */}
          <div className="flex items-center justify-between gap-3 border-b px-4 py-3">
            <span className="min-w-0 truncate font-mono text-xs text-muted-foreground">
              aiscp-demo — example repository
            </span>
            <div className="flex shrink-0 items-center gap-2">
              <span className="hidden font-mono text-xs text-muted-foreground lg:block">
                {DEMO_STEP_STATUS[step]}
              </span>
              <button
                type="button"
                onClick={replay}
                aria-label="Replay demonstration"
                className={cn(buttonVariants({ variant: "ghost", size: "icon-sm" }), "min-h-11 min-w-11")}
              >
                <RotateCcw aria-hidden="true" className="size-4" />
              </button>
              <button
                type="button"
                onClick={() => setPlaying((prev) => !prev)}
                aria-label={playing ? "Pause demonstration" : "Play demonstration"}
                className={cn(buttonVariants({ variant: "ghost", size: "icon-sm" }), "min-h-11 min-w-11")}
              >
                {playing ? (
                  <Pause aria-hidden="true" className="size-4" />
                ) : (
                  <Play aria-hidden="true" className="size-4" />
                )}
              </button>
            </div>
          </div>

          {/* Step progress */}
          <div className="h-1 bg-border" aria-hidden="true">
            <div
              className="h-full origin-left bg-[var(--site-accent)] transition-transform duration-700"
              style={{
                transform: `scaleX(${(step + 1) / DEMO_STEPS.length})`,
                transitionTimingFunction: "var(--site-ease-out)",
              }}
            />
          </div>
          <div
            className="flex gap-1.5 overflow-x-auto px-4 pt-3"
            role="group"
            aria-label="Demonstration stages"
          >
            {DEMO_STEPS.map((label, index) => (
              <button
                key={label}
                type="button"
                onClick={() => {
                  setPlaying(false);
                  setStep(index);
                }}
                aria-current={index === step ? "step" : undefined}
                className={cn(
                  "inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-full border px-3 text-xs whitespace-nowrap transition-colors duration-200",
                  index === step
                    ? "border-[var(--site-accent-bright)] bg-[color-mix(in_oklch,var(--site-accent)_22%,transparent)] font-medium text-white"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <span className="font-mono tabular-nums">{index + 1}</span>
                {label}
              </button>
            ))}
          </div>
          <p className="px-4 pt-2 pb-1 font-mono text-xs text-muted-foreground lg:hidden">
            {DEMO_STEP_STATUS[step]}
          </p>

          {/* Three panels */}
          <div className="grid lg:grid-cols-12 lg:divide-x lg:divide-[var(--border)]">
            {/* LEFT: repository tree */}
            <div className="p-3 lg:col-span-3" aria-label="Repository files">
              <div className="flex flex-col gap-4">
                {folders.map((folder) => (
                  <div key={folder} className="flex flex-col gap-1">
                    <span className="flex items-center gap-1.5 px-2 font-mono text-xs text-muted-foreground">
                      <Folder aria-hidden="true" className="size-3.5" />
                      {folder}
                    </span>
                    {DEMO_FILES.filter((f) => f.folder === folder).map((file) => {
                      const isSelected = file.id === selectedFile.id;
                      const isVulnHighlighted = step === 1 && file.id === vulnerableFileId;
                      const firstFinding = file.findings[0];
                      return (
                        <button
                          key={file.id}
                          type="button"
                          onClick={() => selectFile(file)}
                          aria-current={isSelected ? "true" : undefined}
                          className={cn(
                            "flex min-h-11 w-full items-center gap-2 rounded-md px-2 text-left transition-colors duration-200",
                            isSelected
                              ? "bg-secondary text-foreground"
                              : "text-muted-foreground hover:bg-secondary/60 hover:text-foreground",
                            isVulnHighlighted &&
                              "bg-[color-mix(in_oklch,var(--destructive)_14%,transparent)] shadow-[inset_2px_0_0_var(--destructive)]",
                          )}
                        >
                          <FileCode aria-hidden="true" className="size-4 shrink-0" />
                          <span className="min-w-0 flex-1 truncate font-mono text-xs">{file.label}</span>
                          {firstFinding && showFindings && (
                            <span
                              aria-hidden="true"
                              className={cn(
                                "size-2 shrink-0 rounded-full",
                                SEVERITY_CLASSES[firstFinding.severity].dot,
                                isVulnHighlighted && "site-pulse-dot",
                              )}
                            />
                          )}
                          {firstFinding && (
                            <span className="sr-only">
                              {file.findings.length} finding{file.findings.length === 1 ? "" : "s"},{" "}
                              {firstFinding.severityLabel} severity
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </div>
                ))}
              </div>
              <div className="mt-5 flex flex-col gap-1.5 border-t px-2 pt-4 font-mono text-xs text-muted-foreground">
                <span className="flex justify-between gap-3">
                  <span>Default branch</span>
                  <span className="text-foreground">main</span>
                </span>
                <span className="flex justify-between gap-3">
                  <span>Files</span>
                  <span className="text-foreground tabular-nums">4</span>
                </span>
                <span className="flex justify-between gap-3">
                  <span>Findings</span>
                  <span className="text-foreground tabular-nums">3</span>
                </span>
                <span className="flex justify-between gap-3">
                  <span>Source</span>
                  <span className="text-foreground">Example data</span>
                </span>
              </div>
              <p className="mt-4 flex items-center gap-2 px-2 font-mono text-xs text-muted-foreground">
                <span
                  aria-hidden="true"
                  className={cn(
                    "size-1.5 rounded-full",
                    step === 1 ? "site-pulse-dot bg-[var(--site-accent-bright)]" : "bg-muted-foreground/50",
                  )}
                />
                {step === 0
                  ? "4 files · not scanned yet"
                  : step === 1
                    ? "Scanning 4 files…"
                    : "3 findings in 3 files · example data"}
              </p>
            </div>

            {/* MIDDLE: findings + source preview */}
            <div className="flex flex-col gap-3 border-t p-3 lg:col-span-4 lg:border-t-0" aria-label="Findings and source code">
              <div className="flex min-h-[7.5rem] flex-col gap-2">
                {!showFindings ? (
                  <div className="flex flex-1 flex-col items-start justify-center gap-1.5 rounded-lg border border-dashed p-3">
                    <span className="flex items-center gap-2 text-sm text-muted-foreground">
                      {step === 1 && (
                        <span aria-hidden="true" className="site-pulse-dot size-1.5 rounded-full bg-[var(--site-accent-bright)]" />
                      )}
                      {step === 0 ? "No scan yet in this demonstration" : "Scanning — findings will appear here"}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      Press play, or click a file to jump to its findings.
                    </span>
                  </div>
                ) : selectedFile.findings.length === 0 ? (
                  <div className="flex flex-1 flex-col items-start justify-center gap-1.5 rounded-lg border border-dashed p-3">
                    <span className="flex items-center gap-2 text-sm text-muted-foreground">
                      <CircleCheck aria-hidden="true" className="size-4 text-status-ok" />
                      No findings in this file
                    </span>
                    <span className="text-xs text-muted-foreground">
                      Example data — the scanner reported nothing here.
                    </span>
                  </div>
                ) : (
                  <>
                    {selectedFile.findings.map((finding) => {
                      const active = finding.id === selectedFinding?.id;
                      return (
                        <button
                          key={finding.id}
                          type="button"
                          onClick={() => selectFinding(finding)}
                          aria-pressed={active}
                          className={cn(
                            "flex min-h-11 w-full items-center gap-2.5 rounded-lg border px-3 py-2 text-left transition-colors duration-200",
                            active
                              ? "border-[var(--site-accent)] bg-secondary"
                              : "border-border hover:bg-secondary/60",
                          )}
                        >
                          <span
                            className={cn(
                              "shrink-0 rounded border px-1.5 py-0.5 text-xs leading-4",
                              SEVERITY_CLASSES[finding.severity].chip,
                            )}
                          >
                            {finding.severityLabel}
                          </span>
                          <span className="min-w-0 flex-1 truncate text-sm">{finding.title}</span>
                          <span className="shrink-0 font-mono text-xs text-muted-foreground">
                            {finding.cwe}
                          </span>
                        </button>
                      );
                    })}
                    {step >= 3 && selectedFinding && (
                      <p key={selectedFinding.id} className="site-enter px-1 text-sm leading-6 text-muted-foreground" style={{ animationDuration: "320ms" }}>
                        {selectedFinding.summary}
                      </p>
                    )}
                  </>
                )}
              </div>

              <div
                role="group"
                aria-label={`Source code of ${selectedFile.path}`}
                className="h-[17.5rem] overflow-auto rounded-lg border bg-[#0b0e13] p-3"
              >
                <CodeLines lines={selectedFile.lines} highlightLine={codeHighlightLine} />
              </div>
            </div>

            {/* RIGHT: AI proposal, validation, human decision, PR */}
            <div className="flex flex-col gap-4 border-t p-4 lg:col-span-5 lg:border-t-0" aria-label="Remediation proposal and validation">
              <div className="flex items-center justify-between gap-3">
                <h3 className="flex items-center gap-2 text-sm font-medium">
                  <Bot aria-hidden="true" className="size-4 text-[var(--site-accent-bright)]" />
                  AI remediation
                </h3>
                <span className="rounded border px-2 py-0.5 font-mono text-xs text-muted-foreground">
                  Example data
                </span>
              </div>

              {step < 4 || !selectedFinding ? (
                <div className="flex flex-1 flex-col items-start justify-center gap-1.5 rounded-lg border border-dashed p-4">
                  <span className="text-sm text-muted-foreground">
                    {selectedFinding
                      ? `No proposal yet for “${selectedFinding.title}”`
                      : "Select a file with a finding to see its proposal"}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {step === 3
                      ? "Finding selected — the proposal is next in the demonstration."
                      : "Advance the demonstration to generate a proposal."}
                  </span>
                </div>
              ) : (
                <>
                  <div key={selectedFinding.id} className="site-enter flex flex-col gap-1.5" style={{ animationDuration: "320ms" }}>
                    <p className="text-sm leading-6">{selectedFinding.proposal.explanation}</p>
                    <p className="font-mono text-xs text-muted-foreground">
                      Single-file proposal · platform-built diff · {selectedFinding.cwe}
                    </p>
                  </div>

                  <div role="group" aria-label="Code view" className="flex rounded-lg border p-0.5">
                    {(["original", "proposed", "diff"] as const).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        onClick={() => setModeOverride(mode)}
                        aria-pressed={effectiveMode === mode}
                        className={cn(
                          "min-h-11 flex-1 rounded-md text-sm capitalize transition-colors duration-200",
                          effectiveMode === mode
                            ? "bg-secondary font-medium text-foreground"
                            : "text-muted-foreground hover:text-foreground",
                        )}
                      >
                        {mode}
                      </button>
                    ))}
                  </div>

                  <div className="h-[13rem] overflow-auto rounded-lg border bg-[#0b0e13] p-3">
                    {effectiveMode === "original" && (
                      <CodeLines lines={selectedFile.lines} highlightLine={selectedFinding.line} />
                    )}
                    {effectiveMode === "proposed" && (
                      <div className="font-mono text-xs leading-6">
                        {selectedFinding.proposal.proposedLines.map((line, i) => (
                          <div
                            key={`${selectedFinding.id}-prop-${i}`}
                            className="site-enter flex min-w-max bg-[var(--site-diff-add-bg)]"
                            style={{ animationDelay: `${i * 70}ms`, animationDuration: "320ms" }}
                          >
                            <span aria-hidden="true" className="w-6 shrink-0 text-center text-status-ok select-none">
                              +
                            </span>
                            <span className="whitespace-pre">
                              <HighlightedLine line={line} lineKey={`prop-${i}`} />
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                    {effectiveMode === "diff" && (
                      <div className="font-mono text-xs leading-6">
                        {selectedFinding.proposal.diffLines.map((line, i) => (
                          <div
                            key={`${selectedFinding.id}-diff-${i}`}
                            className={cn(
                              "site-enter flex min-w-max",
                              line.type === "del" && "bg-[var(--site-diff-del-bg)]",
                              line.type === "add" && "bg-[var(--site-diff-add-bg)]",
                            )}
                            style={{ animationDelay: `${i * 70}ms`, animationDuration: "320ms" }}
                          >
                            <span
                              aria-hidden="true"
                              className={cn(
                                "w-6 shrink-0 text-center select-none",
                                line.type === "del" && "text-status-error",
                                line.type === "add" && "text-status-ok",
                                line.type === "ctx" && "text-muted-foreground",
                              )}
                            >
                              {line.type === "del" ? "-" : line.type === "add" ? "+" : ""}
                            </span>
                            <span className="whitespace-pre">
                              <HighlightedLine line={line.text} lineKey={`diff-${i}`} />
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {step >= 6 && (
                    <div key={`${selectedFinding.id}-checks`} className="flex flex-col">
                      {selectedFinding.proposal.checks.map((check, i) => (
                        <div
                          key={check.label}
                          className="site-enter flex items-start justify-between gap-3 border-t py-2.5 first:border-t-0"
                          style={{ animationDelay: `${i * 180}ms`, animationDuration: "380ms" }}
                        >
                          <div className="flex min-w-0 flex-col gap-0.5">
                            <span className="text-sm">{check.label}</span>
                            <span className="text-xs leading-5 text-muted-foreground">{check.detail}</span>
                          </div>
                          <VerdictChip verdict={check.verdict} />
                        </div>
                      ))}
                    </div>
                  )}

                  {step >= 7 && !dismissed && (
                    <div className="site-enter flex flex-col gap-3 rounded-lg border border-[var(--site-accent)] p-4" style={{ animationDuration: "380ms" }}>
                      <div className="flex flex-col gap-1">
                        <h4 className="flex items-center gap-2 text-sm font-medium">
                          <Lock aria-hidden="true" className="size-4 text-[var(--site-accent-bright)]" />
                          Your decision
                        </h4>
                        <p className="text-sm leading-6 text-muted-foreground">
                          Accept to publish a pull request, or dismiss the proposal. The AI cannot
                          approve its own fix.
                        </p>
                        {hasFailed && (
                          <p className="text-xs leading-5 text-status-error">
                            Publishing is blocked while a check stands Failed.
                          </p>
                        )}
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <button
                          type="button"
                          disabled={hasFailed}
                          onClick={() => {
                            setPlaying(false);
                            setStep(8);
                          }}
                          className={buttonVariants({ variant: "default", size: "sm" })}
                        >
                          Accept fix
                        </button>
                        <button
                          type="button"
                          onClick={() => setDismissed(true)}
                          className={buttonVariants({ variant: "outline", size: "sm" })}
                        >
                          Dismiss
                        </button>
                      </div>
                    </div>
                  )}

                  {step >= 7 && dismissed && (
                    <div className="flex flex-col items-start gap-2 rounded-lg border border-dashed p-4">
                      <p className="text-sm leading-6 text-muted-foreground">
                        Proposal dismissed in this demonstration — no pull request was created.
                      </p>
                      <button
                        type="button"
                        onClick={() => setDismissed(false)}
                        className={buttonVariants({ variant: "outline", size: "sm" })}
                      >
                        Restore proposal
                      </button>
                    </div>
                  )}

                  {step >= 8 && !dismissed && (
                    <div className="site-enter flex flex-col gap-2 rounded-lg border border-[color-mix(in_oklch,var(--status-ok)_40%,transparent)] bg-[color-mix(in_oklch,var(--status-ok)_8%,transparent)] p-4" style={{ animationDuration: "380ms" }}>
                      <h4 className="flex items-center gap-2 text-sm font-medium">
                        <GitPullRequest aria-hidden="true" className="size-4 text-status-ok" />
                        {hasFailed ? "Pull request blocked" : selectedFinding.proposal.prTitle}
                      </h4>
                      <p className="truncate font-mono text-xs text-muted-foreground">
                        {selectedFinding.proposal.branch}
                      </p>
                      <div className="flex flex-wrap items-center gap-2 pt-1">
                        {hasFailed ? (
                          <span className="rounded border border-[color-mix(in_oklch,var(--status-error)_40%,transparent)] px-2 py-0.5 text-xs text-status-error">
                            Blocked — a check stands Failed
                          </span>
                        ) : (
                          <span className="rounded border border-[color-mix(in_oklch,var(--status-ok)_40%,transparent)] px-2 py-0.5 text-xs text-status-ok">
                            Ready for review
                          </span>
                        )}
                        <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
                          <Lock aria-hidden="true" className="size-3.5" />
                          Merging waits for your explicit action
                        </span>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
