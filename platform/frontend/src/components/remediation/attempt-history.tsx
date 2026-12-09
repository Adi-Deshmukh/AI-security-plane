import { ChevronRight } from "lucide-react";

import type { RemediationOut } from "@/lib/api/remediations";
import { formatRelative, useNow } from "@/lib/relative-time";

import { PatchChecksList } from "./patch-checks-list";
import { RemediationProvenance } from "./provenance";
import { describeRemediationReason } from "./remediation-reason";
import { RemediationStatusBadge } from "./remediation-status-badge";
import { StaticChecksNotice } from "./static-checks-notice";
import { UnifiedDiff } from "./unified-diff";

function AttemptBody({ attempt }: { attempt: RemediationOut }) {
  if (attempt.diff === null) {
    return (
      <div className="flex flex-col gap-2">
        <StaticChecksNotice variant="short" />
        {attempt.reason_code !== null && (
          <p className="text-sm text-muted-foreground">
            {describeRemediationReason(attempt.reason_code)}
          </p>
        )}
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-4">
      <StaticChecksNotice variant="full" />
      <UnifiedDiff diff={attempt.diff} path={attempt.file_path} />
      {attempt.explanation !== null && (
        <div className="max-h-80 overflow-auto rounded-md border bg-muted/40 p-4 text-sm leading-5 break-words whitespace-pre-wrap">
          {attempt.explanation}
        </div>
      )}
      {attempt.checks.length > 0 && (
        <PatchChecksList
          checks={attempt.checks}
          thresholdSeverity={attempt.threshold_severity}
        />
      )}
      <RemediationProvenance attempt={attempt} />
    </div>
  );
}

export function AttemptHistory({ attempts }: { attempts: RemediationOut[] }) {
  const now = useNow();
  if (attempts.length === 0) return null;
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-xs font-semibold text-muted-foreground">
        Previous attempts ({attempts.length})
      </h3>
      <div className="flex flex-col gap-2">
        {attempts.map((attempt) => (
          <details key={attempt.id} className="group rounded-md border">
            <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-4 py-2 text-sm">
              <ChevronRight
                aria-hidden="true"
                className="size-3.5 shrink-0 transition-transform group-open:rotate-90 motion-reduce:transition-none"
              />
              <span className="font-semibold">Attempt {attempt.attempt_number}</span>
              <RemediationStatusBadge status={attempt.status} />
              {attempt.model !== null && (
                <span className="font-mono text-xs text-muted-foreground">{attempt.model}</span>
              )}
              <span className="text-xs text-muted-foreground tabular-nums">
                {formatRelative(Date.parse(attempt.created_at), now)}
              </span>
              {(attempt.status === "rejected" || attempt.status === "failed") && (
                <span className="w-full pl-5 text-xs text-muted-foreground">
                  {describeRemediationReason(attempt.reason_code)}
                </span>
              )}
            </summary>
            <div className="border-t px-4 py-4">
              <AttemptBody attempt={attempt} />
            </div>
          </details>
        ))}
      </div>
    </section>
  );
}
