import { CircleCheck, CircleDashed, CircleX, LoaderCircle, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * ok: passed, completed, merged, live (green). done: set up and in place, such as
 * configured or connected (ink, not green, so green keeps meaning "passed").
 * progress: work in flight. warning and error: amber and red.
 */
export type StatusTone = "ok" | "done" | "progress" | "warning" | "neutral" | "error";

const TONES: Record<StatusTone, { icon: typeof CircleCheck; className: string }> = {
  ok: {
    icon: CircleCheck,
    className:
      "text-status-ok bg-[color-mix(in_oklch,var(--status-ok)_9%,transparent)]",
  },
  warning: {
    icon: TriangleAlert,
    className:
      "text-status-warning bg-[color-mix(in_oklch,var(--status-warning)_9%,transparent)]",
  },
  done: {
    icon: CircleCheck,
    className: "text-foreground bg-muted",
  },
  progress: {
    icon: LoaderCircle,
    className: "text-muted-foreground bg-muted [&>svg]:motion-safe:animate-spin",
  },
  neutral: {
    icon: CircleDashed,
    className:
      "text-status-neutral bg-[color-mix(in_oklch,var(--status-neutral)_9%,transparent)]",
  },
  error: {
    icon: CircleX,
    className:
      "text-status-error bg-[color-mix(in_oklch,var(--status-error)_9%,transparent)]",
  },
};

/** Status is always icon + text, never color alone. */
export function StatusBadge({ tone, children }: { tone: StatusTone; children: ReactNode }) {
  const { icon: Icon, className } = TONES[tone];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs leading-4 font-normal whitespace-nowrap",
        className,
      )}
    >
      <Icon aria-hidden="true" className="size-3" />
      {children}
    </span>
  );
}
