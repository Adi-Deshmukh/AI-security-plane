// Phase numbers match .planning/ROADMAP.md; Findings moved to live implementation in Phase 3.
export const PLACEHOLDERS = {
  pipelines: {
    title: "Pipelines",
    description: "Scan and remediation pipeline runs.",
    heading: "Pipelines are not available yet",
    body: "Live pipeline runs and logs are not implemented yet.",
    phase: 2,
  },
} as const;

export type PlaceholderKey = keyof typeof PLACEHOLDERS;
