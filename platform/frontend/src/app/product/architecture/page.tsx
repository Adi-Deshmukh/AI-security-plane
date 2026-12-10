import type { Metadata } from "next";
import Link from "next/link";

import {
  PageClose,
  PageHero,
  PageSection,
  PrincipleList,
  type Principle,
} from "@/components/site/site-page";
import { cn } from "@/lib/utils";

export const metadata: Metadata = {
  title: "Architecture",
  description:
    "How AI Security Plane is put together: a deterministic control plane over PostgreSQL job queues, with the model limited to proposals and merges reserved for operators.",
};

const FLOW = [
  {
    title: "GitHub repository",
    detail:
      "Code at a commit, read as data. Branches and pull requests are created through the GitHub API with your token.",
    kind: "open",
  },
  {
    title: "AI Security Plane",
    detail:
      "Dashboard (same-origin) · FastAPI orchestration · PostgreSQL queues and state · scan and remediation workers",
    kind: "core",
  },
  {
    title: "Finding, proposal, verdict",
    detail:
      "Evidence-grounded findings, a single-file proposal, then deterministic checks with Passed, Failed, or Not applicable.",
    kind: "solid",
  },
  {
    title: "Pull request, merged by you",
    detail:
      "Published only after acceptance with no failed checks. Merging verifies the head SHA and waits for your explicit action.",
    kind: "open",
  },
] as const;

const EXTERNAL = [
  {
    title: "AI provider (operator-configured)",
    detail:
      "Sees only bounded, secret-masked file windows. Returns proposals, never instructions the platform obeys blindly.",
  },
  {
    title: "CI on your repository",
    detail: "An installed workflow triggers incremental scans on pushes and pull requests.",
  },
] as const;

const PRINCIPLES: Principle[] = [
  {
    heading: "A modular monolith with workers, not a pile of services",
    body: "One FastAPI backend owns orchestration, and background workers run scans and remediation proposals as queued jobs. PostgreSQL is the source of truth for pipeline state. There is no hidden in-memory workflow.",
    points: [
      "Scan and remediation queues claim work with leases, heartbeats, and recovery",
      "A single worker loop runs both job kinds so neither starves the other",
      "Every run keeps persistent state, history, and a failure reason",
    ],
  },
  {
    heading: "The model proposes; the platform decides",
    body: "State transitions belong to deterministic backend code. The model returns one strict, bounded proposal object per finding. There is no approval field for it to set, and malformed output is rejected outright.",
    points: [
      "The platform builds the unified diff and its digest, never the model",
      "Findings from the model must cite evidence lines that verify in the file",
      "Scope guards reject proposals that leave the finding's file or bounds",
    ],
  },
  {
    heading: "Same-origin browser, backend-held secrets",
    body: "The dashboard talks only to its own origin; requests are proxied to the backend. GitHub and AI credentials are encrypted at rest, write-only in the interface, and decrypted only inside the backend service that calls the provider.",
    points: [
      "Secrets are masked and redacted before any file reaches a model",
      "Settings responses expose presence, never the secret itself",
      "No credential is ever handed to a sandbox worker, proposal, or pull request body",
    ],
  },
  {
    heading: "Repository code is data, never executed here",
    body: "Scans and proposals read repository content from git objects at a commit. No repository code runs in the API or worker process, and no sandbox executes proposed fixes today.",
    points: [
      "Validation is deterministic guards plus a static re-scan of patched content",
      "Pull request descriptions state that fixes were not sandbox-validated",
      "Verdicts distinguish Passed, Failed, and Not applicable, honestly",
    ],
  },
];

export default function ArchitecturePage() {
  return (
    <>
      <PageHero
        id="architecture-heading"
        title="One control plane. Deterministic by design"
        lede="A modular monolith and its workers, orchestrated deterministically over PostgreSQL, with AI limited to proposals and every merge reserved for an operator."
      />

      <PageSection id="diagram" heading="How a finding moves through the system">
        <div className="flex flex-col gap-10">
          <ol aria-label="System flow" className="relative flex flex-col">
            <span
              aria-hidden="true"
              className="absolute top-3 bottom-3 left-[11px] w-0.5 bg-[var(--ink-950)]"
            />
            {FLOW.map((step) => (
              <li key={step.title} className="relative flex gap-6 pb-10 last:pb-0">
                <span
                  aria-hidden="true"
                  className={cn(
                    "relative z-10 mt-0.5 size-6 shrink-0 rounded-full border-[3px] border-[var(--ink-950)]",
                    step.kind === "open" ? "bg-[var(--ink-50)]" : "bg-[var(--ink-950)]",
                    step.kind === "core" && "outline-4 outline-offset-4 outline-[var(--ink-200)] outline-solid",
                  )}
                />
                <div className="flex flex-col gap-1.5">
                  <p className="text-xl leading-7 font-medium">{step.title}</p>
                  <p className="max-w-xl text-[15px] leading-6 text-muted-foreground">
                    {step.detail}
                  </p>
                </div>
              </li>
            ))}
          </ol>
          <div className="grid gap-4 sm:grid-cols-2">
            {EXTERNAL.map((item) => (
              <div
                key={item.title}
                className="flex flex-col gap-1.5 rounded-[14px] border border-dashed border-[var(--ink-300)] p-5"
              >
                <p className="text-base leading-6 font-medium">{item.title}</p>
                <p className="text-sm leading-6 text-muted-foreground">{item.detail}</p>
              </div>
            ))}
          </div>
          <p className="max-w-xl text-[15px] leading-6 text-muted-foreground">
            The dashed boxes are operator-configured connections. Everything between them (state,
            diffs, verdicts, and merges) is owned by deterministic platform code.{" "}
            <Link
              href="/product/security-model"
              className="font-medium text-foreground underline decoration-[var(--ink-300)] hover:decoration-[var(--ink-950)]"
            >
              See the security model
            </Link>
          </p>
        </div>
      </PageSection>

      <PageSection id="principles" heading="The rules the architecture enforces" tinted>
        <PrincipleList principles={PRINCIPLES} />
      </PageSection>

      <PageClose id="architecture-close-heading" heading="Deterministic underneath. Human at the gate" />
    </>
  );
}
