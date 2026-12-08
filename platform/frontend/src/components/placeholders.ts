// Phase numbers match .planning/ROADMAP.md: Phase 2 delivers repositories and the pipeline core,
// Phase 3 delivers scanning and the findings dashboard.
export const PLACEHOLDERS = {
  repositories: {
    title: "Repositories",
    description: "Connected GitHub repositories.",
    heading: "Repositories are not available yet",
    body: "Connecting and listing GitHub repositories is not implemented yet.",
    phase: 2,
  },
  findings: {
    title: "Findings",
    description: "Security findings across your repositories.",
    heading: "Findings are not available yet",
    body: "Scanning and triaging findings is not implemented yet.",
    phase: 3,
  },
  pipelines: {
    title: "Pipelines",
    description: "Scan and remediation pipeline runs.",
    heading: "Pipelines are not available yet",
    body: "Live pipeline runs and logs are not implemented yet.",
    phase: 2,
  },
} as const;

export type PlaceholderKey = keyof typeof PLACEHOLDERS;
