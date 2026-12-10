/**
 * The hero's commit graph, as data. One finding walks the real pipeline: it
 * branches off main, gathers a proposal and its verdict commits, and merges
 * back only at a human click. Every value is example data and is labelled as
 * such wherever it renders. Verdicts mirror the product's honest vocabulary:
 * Test execution is Not applicable, never a pass.
 */

export type NodeKind = "commit" | "finding" | "proposal" | "passed" | "neutral" | "merge";
export type Lane = "main" | "fix";

export interface GraphNode {
  id: string;
  kind: NodeKind;
  lane: Lane;
  /** Position along the graph's time axis, in scene units */
  x: number;
  title: string;
  /** Data line: SHA, path, or verdict */
  meta: string;
}

/** z offset of the fix lane (towards the camera) */
export const FIX_LANE_Z = 2.4;
/** Where the fix branch leaves main and where it merges back */
export const FORK_X = -2;
export const MERGE_X = 9.6;
export const BRANCH_NAME = "aiscp/fix-a1b2c3d4-a1";

export const GRAPH_NODES: GraphNode[] = [
  {
    id: "repo",
    kind: "commit",
    lane: "main",
    x: -8.4,
    title: "Repository connected",
    meta: "main · 4e1c09a",
  },
  {
    id: "scan",
    kind: "commit",
    lane: "main",
    x: -5.2,
    title: "Full scan, 131 rules",
    meta: "1,284 files read as data",
  },
  {
    id: "finding",
    kind: "finding",
    lane: "main",
    x: FORK_X,
    title: "Finding: SQL injection",
    meta: "checkout.ts:142 · CWE-89",
  },
  {
    id: "proposal",
    kind: "proposal",
    lane: "fix",
    x: 1,
    title: "Model proposes a fix",
    meta: "platform builds the diff",
  },
  {
    id: "scope",
    kind: "passed",
    lane: "fix",
    x: 3.1,
    title: "Scope guard",
    meta: "Passed",
  },
  {
    id: "rescan",
    kind: "passed",
    lane: "fix",
    x: 5.2,
    title: "Static re-scan",
    meta: "Passed",
  },
  {
    id: "tests",
    kind: "neutral",
    lane: "fix",
    x: 7,
    title: "Test execution",
    meta: "Not applicable",
  },
  {
    id: "merge",
    kind: "merge",
    lane: "main",
    x: MERGE_X,
    title: "Merge",
    meta: "waits for your click",
  },
];

/** Background branches that give the scene depth: z offset and opacity */
export const DEPTH_LANES = [
  { z: -3.2, opacity: 0.5 },
  { z: -6.8, opacity: 0.28 },
] as const;

/** Nodes whose data line is shown beside the title; the rest show the title only. */
export const LABEL_META = new Set(["finding", "scope", "rescan", "tests", "merge"]);

/**
 * Maps hero scroll progress (0..1) to how much of the fix branch is drawn
 * (0..1). A short lead-in keeps the first frames on the fork itself, and the
 * branch completes slightly before the end so the merge holds on screen.
 */
export function branchDrawFor(progress: number): number {
  const p = Math.min(Math.max(progress, 0), 1);
  return Math.min(Math.max((p - 0.06) / 0.8, 0), 1);
}

/** True once the drawn branch has reached a node at arc fraction `at`. */
export function isReached(draw: number, at: number): boolean {
  return draw >= at - 0.004;
}
