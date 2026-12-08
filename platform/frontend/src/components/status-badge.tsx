import { CircleCheck, CircleDashed, CircleX, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export type StatusTone = "ok" | "warning" | "neutral" | "error";

const TONES: Record<StatusTone, { icon: typeof CircleCheck; className: string }> = {
  ok: {
    icon: CircleCheck,
    className:
      "text-status-ok bg-[color-mix(in_oklch,var(--status-ok)_10%,transparent)] border-[color-mix(in_oklch,var(--status-ok)_30%,transparent)]",
  },
  warning: {
    icon: TriangleAlert,
    className:
      "text-status-warning bg-[color-mix(in_oklch,var(--status-warning)_10%,transparent)] border-[color-mix(in_oklch,var(--status-warning)_30%,transparent)]",
  },
  neutral: {
    icon: CircleDashed,
    className:
      "text-status-neutral bg-[color-mix(in_oklch,var(--status-neutral)_10%,transparent)] border-[color-mix(in_oklch,var(--status-neutral)_30%,transparent)]",
  },
  error: {
    icon: CircleX,
    className:
      "text-status-error bg-[color-mix(in_oklch,var(--status-error)_10%,transparent)] border-[color-mix(in_oklch,var(--status-error)_30%,transparent)]",
  },
};

/** Status is always icon + text, never color alone. */
export function StatusBadge({ tone, children }: { tone: StatusTone; children: ReactNode }) {
  const { icon: Icon, className } = TONES[tone];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded border px-2 py-0.5 text-xs leading-4 font-normal whitespace-nowrap",
        className,
      )}
    >
      <Icon aria-hidden="true" className="size-3" />
      {children}
    </span>
  );
}
