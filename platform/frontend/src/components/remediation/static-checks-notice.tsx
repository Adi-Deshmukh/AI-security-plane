import { Info } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

export const STATIC_CHECKS_NOTICE_BODY =
  "No sandbox or runtime validation was performed. This patch passed deterministic patch guards and a static re-scan of the changed file; it has not been run, built or exercised. Review the diff before accepting.";

export const STATIC_CHECKS_NOTICE_SHORT = "No sandbox or runtime validation was performed.";

/**
 * Persistent honesty notice. Not dismissible, no close button, and no `role="alert"` (it is not
 * an error and must not be re-announced on every poll).
 */
export function StaticChecksNotice({ variant = "full" }: { variant?: "full" | "short" }) {
  if (variant === "short") {
    return <p className="text-sm text-muted-foreground">{STATIC_CHECKS_NOTICE_SHORT}</p>;
  }
  return (
    <Alert role={undefined}>
      <Info aria-hidden="true" className="size-4" />
      <AlertTitle>Static checks only</AlertTitle>
      <AlertDescription>{STATIC_CHECKS_NOTICE_BODY}</AlertDescription>
    </Alert>
  );
}
