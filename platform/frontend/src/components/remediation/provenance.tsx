import { GitCommitHorizontal } from "lucide-react";

import { DetailField } from "@/components/findings/detail-field";
import type { RemediationOut } from "@/lib/api/remediations";
import { formatTimestamp } from "@/lib/relative-time";

/** Read-only provenance grid for an attempt (only fields the API actually returned). */
export function RemediationProvenance({ attempt }: { attempt: RemediationOut }) {
  return (
    <section className="flex flex-col gap-2">
      <h3 className="text-xs font-medium text-muted-foreground">Provenance</h3>
      <dl className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <DetailField label="Source commit">
          <span
            className="inline-flex items-center gap-1.5 font-mono text-xs"
            title={attempt.commit_sha}
          >
            <GitCommitHorizontal aria-hidden="true" className="size-3.5 text-muted-foreground" />
            {attempt.commit_sha.slice(0, 7)}
          </span>
        </DetailField>
        <DetailField label="File">
          <span className="font-mono text-xs break-all">{attempt.file_path}</span>
        </DetailField>
        {attempt.blob_sha !== null && (
          <DetailField label="Original blob">
            <span className="font-mono text-xs" title={attempt.blob_sha}>
              {attempt.blob_sha.slice(0, 12)}
            </span>
          </DetailField>
        )}
        {attempt.provider !== null && attempt.model !== null && (
          <DetailField label="Model">
            <span className="font-mono text-xs">
              {attempt.provider} / {attempt.model}
            </span>
          </DetailField>
        )}
        {attempt.prompt_version !== null && (
          <DetailField label="Prompt version">
            <span className="font-mono text-xs">{attempt.prompt_version}</span>
          </DetailField>
        )}
        {attempt.diff_sha256 !== null && (
          <DetailField label="Diff digest">
            <span className="font-mono text-xs" title={attempt.diff_sha256}>
              sha256:{attempt.diff_sha256.slice(0, 12)}
            </span>
          </DetailField>
        )}
        <DetailField label="Created">
          <span className="tabular-nums">{formatTimestamp(attempt.created_at)}</span>
        </DetailField>
      </dl>
    </section>
  );
}
