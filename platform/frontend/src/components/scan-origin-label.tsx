import { GitCommitHorizontal } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

/**
 * Labels work that came from an incremental (push) scan with the commit it scanned
 * (quick 261210-3ng). Renders nothing for full scans. The subject is untrusted repository text:
 * it is rendered as plain text only.
 */
export function ScanOriginLabel({
  mode,
  commitSha,
  commitSubject,
  className,
}: {
  mode: string | null | undefined;
  commitSha: string | null | undefined;
  commitSubject?: string | null;
  className?: string;
}) {
  if (mode !== "incremental" || !commitSha) return null;
  const short = commitSha.slice(0, 7);
  const title = commitSubject ? `${commitSha}\n${commitSubject}` : commitSha;
  return (
    <span
      className={cn("inline-flex max-w-full min-w-0 items-center gap-1.5", className)}
      title={title}
      data-testid="scan-origin-label"
    >
      <Badge variant="outline" className="shrink-0 gap-1 font-normal">
        <GitCommitHorizontal aria-hidden className="size-3" />
        Incremental
        <span className="font-mono">{short}</span>
      </Badge>
      {commitSubject ? (
        <span className="min-w-0 truncate text-xs text-muted-foreground">{commitSubject}</span>
      ) : null}
    </span>
  );
}
