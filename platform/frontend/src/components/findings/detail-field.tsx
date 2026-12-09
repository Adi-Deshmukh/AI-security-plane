import type { ReactNode } from "react";

/** Shared `dt`/`dd` pair (12px muted label, 14px value) used by finding and remediation views. */
export function DetailField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 border-b pb-3 last:border-b-0 last:pb-0">
      <dt className="text-xs leading-4 text-muted-foreground">{label}</dt>
      <dd className="text-sm leading-5 text-foreground">{children}</dd>
    </div>
  );
}
