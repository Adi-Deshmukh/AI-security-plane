export interface PipelineStage {
  id: string;
  title: string;
  /** One-line label for strips and rails */
  summary: string;
  /** Longer explanation for the how-it-works page and the 3D info panel */
  detail: string;
}

/**
 * The implemented workflow as eight pipeline nodes, in order. Copy is
 * deliberately bounded to what the product does today: deterministic
 * pattern detection, LLM assistance only when a provider is configured,
 * deterministic validation, and human-controlled pull requests. No sandbox
 * execution exists or is implied, and the AI never approves its own fixes.
 */
export const PIPELINE_STAGES: PipelineStage[] = [
  {
    id: "repository",
    title: "GitHub Repository",
    summary: "Your code at a commit, connected with a GitHub token",
    detail:
      "The starting point: a repository tree read as data. Nothing executes to connect it — files are listed and read at a chosen commit.",
  },
  {
    id: "scanner",
    title: "Repository Scanner",
    summary: "Files are walked and indexed; secrets are masked first",
    detail:
      "The scanner walks the tree and reads bounded file windows. Secret shapes are masked before anything leaves the backend for analysis.",
  },
  {
    id: "detection",
    title: "Vulnerability Detection",
    summary: "Pattern rules flag a vulnerable file with evidence lines",
    detail:
      "Deterministic rules identify the vulnerable file and its exact lines. The finding carries severity, category, and the evidence quote a reviewer can verify in the file.",
  },
  {
    id: "analysis",
    title: "AI Analysis",
    summary: "The LLM explains the finding — grounded in verified evidence",
    detail:
      "When a provider is configured, the model reviews the masked window, can confirm or reject pattern hits, and must cite evidence lines the platform verifies. Ungrounded reports are discarded and counted.",
  },
  {
    id: "remediation",
    title: "Remediation Engine",
    summary: "A single-file proposal; the platform builds the diff",
    detail:
      "The model returns bounded replacement text for one file. The platform builds the unified diff and its digest — the model never supplies a diff, and never an approval.",
  },
  {
    id: "validation",
    title: "Patch Validation",
    summary: "Deterministic guards and static re-scan, honestly reported",
    detail:
      "Scope guards reject out-of-scope proposals, then static checks re-scan the patched content. Passed, Failed, and Not applicable are distinct verdicts — a check that did not run is never a pass, and a Failed check blocks publishing.",
  },
  {
    id: "human",
    title: "Human Review",
    summary: "Your decision gate: accept, dismiss, or regenerate",
    detail:
      "The proposal waits here. Nothing publishes until you accept it — the AI cannot approve its own fix, and this gate is deliberately separate from every automated stage.",
  },
  {
    id: "pull-request",
    title: "Pull Request",
    summary: "Published for review; merged only by your explicit action",
    detail:
      "An accepted fix with no failed checks publishes on its own branch as a ready-for-review pull request. Merging verifies the head SHA, never force-pushes, and waits for your explicit action.",
  },
];

export function PipelineStageList() {
  return (
    <ol className="flex flex-col">
      {PIPELINE_STAGES.map((stage, index) => (
        <li
          key={stage.id}
          className="grid gap-2 border-t py-6 first:border-t-0 first:pt-0 sm:grid-cols-[3rem_1fr] sm:gap-4"
        >
          <span className="font-mono text-sm leading-6 text-muted-foreground tabular-nums">
            {String(index + 1).padStart(2, "0")}
          </span>
          <div className="flex flex-col gap-2">
            <h3 className="text-base leading-6 font-medium">{stage.title}</h3>
            <p className="max-w-2xl text-sm leading-6 text-muted-foreground">{stage.detail}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}
