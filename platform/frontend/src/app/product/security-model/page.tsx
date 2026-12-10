import type { Metadata } from "next";

import {
  PageClose,
  PageHero,
  PageSection,
  PrincipleList,
  type Principle,
} from "@/components/site/site-page";
import { VerdictChip } from "@/components/site/verdict-chip";

export const metadata: Metadata = {
  title: "Security model",
  description:
    "Deterministic orchestration, untrusted model output, backend-held secrets, honest validation verdicts, and merges that require an operator.",
};

const PRINCIPLES: Principle[] = [
  {
    heading: "The orchestrator decides, the model proposes",
    body: "Pipeline state transitions are deterministic backend code. The model can only return a bounded, single-file replacement. There is no approval field for it to set.",
    points: [
      "Strict output contract: malformed replies are rejected outright, never coerced into a fix",
      "The platform builds the unified diff and its digest from the original file",
      "The model cannot change scan state, finding status, or ignored findings",
    ],
  },
  {
    heading: "Repository content is untrusted input",
    body: "Code under review is read as data, from git objects at the finding's commit. AI output is treated the same way, and every proposal passes scope guards before a diff exists.",
    points: [
      "One file per proposal, read through a bounded, redacted window",
      "Out-of-scope replacements are rejected by deterministic guards",
      "Untrusted code never runs in the API or worker process",
    ],
  },
  {
    heading: "Secrets stay on the backend",
    body: "GitHub and AI credentials are encrypted at rest, write-only in the interface, and decrypted only inside the backend service that needs them.",
    points: [
      "Files are masked and redacted before anything reaches a model provider",
      "Settings responses expose presence, never the secret itself",
      "Credentials are never handed to a proposed fix or a pull request body",
    ],
  },
  {
    heading: "Validation without theatre",
    body: "Checks are deterministic guards plus a static re-scan of the patched content. There is no sandbox today, and nothing on this site pretends otherwise.",
    points: [
      "Passed means a check ran and succeeded; Failed blocks publishing",
      "Not applicable means nothing meaningful ran, and it is never reported as a pass",
      "Pull request descriptions state plainly that the fix was not sandbox-validated",
    ],
  },
  {
    heading: "Merging is an operator action",
    body: "A fix publishes only after you accept it and no check stands failed. Merging then waits for your explicit click, with the pull request head verified first.",
    points: [
      "If the head moved since the platform produced it, the merge is refused",
      "Conflicts rebuild the fix as a new pull request for fresh review, never a force-push",
      "The merge lands at the verified head SHA, and the branch is deleted afterwards",
    ],
  },
];

export default function SecurityModelPage() {
  return (
    <>
      <PageHero
        id="security-heading"
        title="Deterministic control, human authority"
        lede="AI Security Control Plane is a security product, so it holds itself to the rules it checks in your code: untrusted input, least authority, and no claims without evidence."
      >
        <div
          className="site-enter flex flex-wrap items-center gap-2 pt-2"
          style={{ animationDelay: "180ms" }}
          aria-label="Validation verdicts"
        >
          <VerdictChip verdict="PASSED" />
          <VerdictChip verdict="FAILED" />
          <VerdictChip verdict="NOT_APPLICABLE" />
          <span className="pl-1 text-sm text-muted-foreground">
            Three verdicts, and a check that did not run is never the first one
          </span>
        </div>
      </PageHero>

      <PageSection id="principles" heading="Five working principles">
        <PrincipleList principles={PRINCIPLES} />
      </PageSection>

      <PageSection id="limits" heading="What this site does not claim" tinted>
        <div className="flex max-w-2xl flex-col gap-5 text-lg leading-8 text-muted-foreground">
          <p>
            Detection is pattern-based rules plus grounded LLM analysis. It is not comprehensive
            SAST, and not a substitute for your own review.
          </p>
          <p>
            Validation is deterministic guards and static re-scan. Proposed code is not executed in
            a sandbox, and sandbox validation remains future work.
          </p>
          <p>
            Nothing merges itself. Every pull request waits for an operator, every merge verifies
            the head it lands on, and conflicts always come back for another look.
          </p>
        </div>
      </PageSection>

      <PageClose id="security-close-heading" heading="Hold your fixes to the same standard" />
    </>
  );
}
