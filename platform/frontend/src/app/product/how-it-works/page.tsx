import type { Metadata } from "next";

import { PipelineRail } from "@/components/site/pipeline-rail";
import { PageClose, PageHero, PageSection } from "@/components/site/site-page";
import { VerdictChip } from "@/components/site/verdict-chip";

export const metadata: Metadata = {
  title: "How it works",
  description:
    "From repository connection to deterministic validation and a human-controlled merge: the exact workflow AI Security Control Plane runs today.",
};

const SCANNER_FACTS = [
  {
    title: "131 pattern rules, always deterministic",
    body: "A built-in engine covers common vulnerability patterns and secret shapes. Secret rules stay deterministic even when an AI provider is configured.",
  },
  {
    title: "LLM analysis, only when configured",
    body: "With a provider key set, the model reviews bounded file windows, confirms or rejects pattern hits, and reports findings of its own, each tied to evidence lines.",
  },
  {
    title: "Secrets masked before the model sees them",
    body: "Files are masked with the secret rules and redacted before anything is sent to a provider. Long lines are cut to their masked prefix.",
  },
] as const;

const VERDICTS = [
  {
    verdict: "PASSED" as const,
    body: "The check ran against the proposal and succeeded. A fix with no failed checks can publish after you accept it.",
  },
  {
    verdict: "FAILED" as const,
    body: "The check ran and found a problem. Publishing is blocked while any check stands failed. Regenerate or dismiss instead.",
  },
  {
    verdict: "NOT_APPLICABLE" as const,
    body: "Nothing meaningful ran for this check. It is shown honestly and never counted as a pass.",
  },
] as const;

const CI_STEPS = [
  {
    title: "Install it once",
    body: "From a repository page, install the CI workflow. It lives in the repository, not hidden in this dashboard.",
  },
  {
    title: "Push or open a pull request",
    body: "CI triggers an incremental scan over what changed, instead of another full-repository pass.",
  },
  {
    title: "Read findings where you already do",
    body: "New and updated findings appear in the same list, labelled with the scan that produced them, ready for the same review flow.",
  },
] as const;

export default function HowItWorksPage() {
  return (
    <>
      <PageHero
        id="how-heading"
        title="From push to pull request, with evidence at every step"
        lede="This is the workflow the product runs today: pattern-based detection, LLM assistance where configured, deterministic validation, and a merge that stays yours."
      />

      <PageSection id="scanner" heading="What the scanner actually does">
        <dl className="grid gap-x-10 gap-y-10 md:grid-cols-3">
          {SCANNER_FACTS.map((fact) => (
            <div key={fact.title} className="flex flex-col gap-3 border-t-2 border-[var(--ink-950)] pt-5">
              <dt className="text-lg leading-7 font-medium">{fact.title}</dt>
              <dd className="text-[15px] leading-6 text-muted-foreground">{fact.body}</dd>
            </div>
          ))}
        </dl>
      </PageSection>

      <PageSection id="stages" heading="The eight stages" tinted>
        <PipelineRail detail />
      </PageSection>

      <PageSection id="ci" heading="Incremental scans from CI">
        <ol className="flex flex-col">
          {CI_STEPS.map((step, index) => (
            <li
              key={step.title}
              className="grid gap-2 border-t py-7 first:border-t-0 first:pt-0 sm:grid-cols-[4rem_1fr]"
            >
              <span className="site-data text-sm leading-7 text-muted-foreground">
                {String(index + 1).padStart(2, "0")}
              </span>
              <div className="flex flex-col gap-1.5">
                <h3 className="text-lg leading-7 font-medium">{step.title}</h3>
                <p className="max-w-xl text-[15px] leading-6 text-muted-foreground">{step.body}</p>
              </div>
            </li>
          ))}
        </ol>
        <p className="max-w-xl pt-8 text-[15px] leading-6 text-muted-foreground">
          Manual full scans remain available from any repository page, with the same findings list
          and the same review flow afterwards.
        </p>
      </PageSection>

      <PageSection id="verdicts" heading="Verdicts that mean what they say" tinted>
        <ul className="flex flex-col">
          {VERDICTS.map((item) => (
            <li
              key={item.verdict}
              className="grid items-start gap-3 border-t py-7 first:border-t-0 first:pt-0 sm:grid-cols-[10rem_1fr]"
            >
              <VerdictChip verdict={item.verdict} />
              <p className="max-w-xl text-[15px] leading-6 text-muted-foreground">{item.body}</p>
            </li>
          ))}
        </ul>
      </PageSection>

      <PageClose id="how-close-heading" heading="Read the stages, then run a scan" />
    </>
  );
}
