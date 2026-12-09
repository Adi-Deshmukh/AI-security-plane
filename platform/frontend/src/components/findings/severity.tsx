import { StatusBadge, type StatusTone } from "@/components/status-badge";
import { cn } from "@/lib/utils";

const SEVERITY_META: Record<string, { label: string; dot: string; text: string }> = {
  critical: { label: "Critical", dot: "bg-severity-critical", text: "text-severity-critical" },
  high: { label: "High", dot: "bg-severity-high", text: "text-severity-high" },
  medium: { label: "Medium", dot: "bg-severity-medium", text: "text-severity-medium" },
  low: { label: "Low", dot: "bg-severity-low", text: "text-severity-low" },
  info: { label: "Info", dot: "bg-severity-info", text: "text-severity-info" },
};

const STATUS_META: Record<string, { label: string; tone: StatusTone }> = {
  open: { label: "Open", tone: "error" },
  reopened: { label: "Reopened", tone: "warning" },
  fixed: { label: "Fixed", tone: "ok" },
  removed: { label: "Removed", tone: "neutral" },
  ignored: { label: "Ignored", tone: "neutral" },
};

export function severityLabel(severity: string): string {
  return SEVERITY_META[severity]?.label ?? severity;
}

export function findingStatusLabel(status: string): string {
  return STATUS_META[status]?.label ?? status;
}

/** Severity is always rendered with a dot + text label, never color alone. */
export function SeverityBadge({ severity }: { severity: string }) {
  const meta = SEVERITY_META[severity] ?? {
    label: severity,
    dot: "bg-muted-foreground",
    text: "text-foreground",
  };
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-xs font-semibold", meta.text)}>
      <span aria-hidden="true" className={cn("size-2 rounded-full", meta.dot)} />
      {meta.label}
    </span>
  );
}

export function FindingStatusBadge({ status }: { status: string }) {
  const meta = STATUS_META[status] ?? { label: status, tone: "neutral" as const };
  return <StatusBadge tone={meta.tone}>{meta.label}</StatusBadge>;
}
