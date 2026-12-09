import { StatusBadge, type StatusTone } from "@/components/status-badge";

const STATUS_META: Record<string, { label: string; tone: StatusTone }> = {
  queued: { label: "Queued", tone: "neutral" },
  running: { label: "Generating", tone: "warning" },
  // A proposal is never "ok": it awaits a human decision.
  proposed: { label: "Awaiting review", tone: "neutral" },
  rejected: { label: "Rejected by patch checks", tone: "error" },
  failed: { label: "Generation failed", tone: "error" },
  accepted: { label: "Accepted", tone: "ok" },
  dismissed: { label: "Dismissed", tone: "neutral" },
  superseded: { label: "Superseded", tone: "neutral" },
};

export function remediationStatusLabel(status: string): string {
  return (STATUS_META[status] ?? { label: status }).label;
}

export function RemediationStatusBadge({ status }: { status: string }) {
  const meta = STATUS_META[status] ?? { label: status, tone: "neutral" as const };
  return <StatusBadge tone={meta.tone}>{meta.label}</StatusBadge>;
}

const CHECK_META: Record<string, { label: string; tone: StatusTone }> = {
  passed: { label: "Passed", tone: "ok" },
  failed: { label: "Failed", tone: "error" },
  not_applicable: { label: "Not applicable", tone: "neutral" },
};

export function CheckResultBadge({ result }: { result: string }) {
  const meta = CHECK_META[result] ?? { label: result, tone: "neutral" as const };
  return <StatusBadge tone={meta.tone}>{meta.label}</StatusBadge>;
}
