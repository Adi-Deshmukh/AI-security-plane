import { StatusBadge, type StatusTone } from "@/components/status-badge";

export type Verdict = "PASSED" | "FAILED" | "NOT_APPLICABLE";

const TONES: Record<Verdict, StatusTone> = {
  PASSED: "ok",
  FAILED: "error",
  NOT_APPLICABLE: "neutral",
};

const LABELS: Record<Verdict, string> = {
  PASSED: "Passed",
  FAILED: "Failed",
  NOT_APPLICABLE: "Not applicable",
};

/** Validation verdict chip. Reuses the dashboard StatusBadge tones so marketing
 *  and product speak the same severity/status language. */
export function VerdictChip({ verdict }: { verdict: Verdict }) {
  return <StatusBadge tone={TONES[verdict]}>{LABELS[verdict]}</StatusBadge>;
}
