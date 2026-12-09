"use client";

import { Check, FileDiff, Loader2, RefreshCw, TriangleAlert, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { QueryError } from "@/components/query-error";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import type { FindingDetailOut } from "@/lib/api/findings";
import {
  isActiveRemediation,
  isConflict,
  useAcceptRemediation,
  useDismissRemediation,
  useRemediations,
  useRequestRemediation,
  type RemediationOut,
} from "@/lib/api/remediations";
import { useSettingsOverview } from "@/lib/api/settings";
import { formatRelative, useNow } from "@/lib/relative-time";

import { AcceptFixDialog } from "./accept-fix-dialog";
import { AttemptHistory } from "./attempt-history";
import { PatchChecksList } from "./patch-checks-list";
import { RemediationProvenance } from "./provenance";
import { RegenerateFixDialog } from "./regenerate-fix-dialog";
import { describeRemediationReason, formatReasonCode } from "./remediation-reason";
import { RemediationStatusBadge, remediationStatusLabel } from "./remediation-status-badge";
import { StaticChecksNotice } from "./static-checks-notice";
import { UnifiedDiff } from "./unified-diff";

const ACCEPT_BLOCKED_HELPER_ID = "accept-blocked-helper";
const ACCEPT_BLOCKED_COPY =
  "Accept is unavailable because a patch check failed. Dismiss this proposal or regenerate it.";
const CAP_REACHED_COPY = (cap: number) =>
  `Attempt limit reached (${cap} per finding). No more fixes can be requested for this finding.`;

function ReasonCode({ code }: { code: string }) {
  return (
    <span className="font-mono text-xs text-muted-foreground">
      Reason code: {formatReasonCode(code)}
    </span>
  );
}

function ExplanationWell({ text }: { text: string }) {
  return (
    <div className="max-h-80 overflow-auto rounded-md border bg-muted/40 p-4 text-sm leading-5 break-words whitespace-pre-wrap">
      {text}
    </div>
  );
}

function GeneratingRow({ startedAt }: { startedAt: string | null }) {
  const now = useNow();
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <Loader2 aria-hidden="true" className="size-4 animate-spin" />
      <span>Generating a proposal. This usually takes under a minute.</span>
      {startedAt !== null && (
        <span className="text-xs text-muted-foreground tabular-nums">
          Started {formatRelative(Date.parse(startedAt), now)}
        </span>
      )}
    </div>
  );
}

export function RemediationCard({ finding }: { finding: FindingDetailOut }) {
  const findingId = finding.id;
  const now = useNow();
  const query = useRemediations(findingId);
  const settingsQuery = useSettingsOverview();
  const request = useRequestRemediation(findingId);
  const accept = useAcceptRemediation(findingId);
  const dismiss = useDismissRemediation(findingId);

  const statusRegionRef = useRef<HTMLDivElement>(null);
  const previousStatus = useRef<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [conflict, setConflict] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const data = query.data;
  const current = data?.current ?? null;
  const cap = data?.attempt_cap ?? 0;
  const used = data?.attempts_used ?? 0;
  const atCap = cap > 0 && used >= cap;
  const eligible = finding.status === "open" || finding.status === "reopened";
  const aiConfigured =
    settingsQuery.data !== undefined &&
    settingsQuery.data.ai_provider !== null &&
    settingsQuery.data.ai_api_key.configured;
  const pending = request.isPending || accept.isPending || dismiss.isPending;

  useEffect(() => {
    const status = current?.status ?? null;
    if (status === previousStatus.current) return;
    const was = previousStatus.current;
    previousStatus.current = status;
    if (was !== null && isActiveRemediation(was) && !isActiveRemediation(status)) {
      setAnnouncement(`Fix proposal ${remediationStatusLabel(status ?? "")}.`);
    }
  }, [current?.status]);

  const focusStatus = () => {
    statusRegionRef.current?.focus();
  };

  const handleError = (err: unknown, action: string) => {
    if (isConflict(err)) {
      setConflict(true);
      void query.refetch();
      return;
    }
    const message = `Couldn't ${action}. Try again; if it keeps failing, check that the backend and worker are running.`;
    toast.error(message);
    setActionError(message);
  };

  const propose = () => {
    request.mutate(undefined, {
      onSuccess: () => {
        toast.success("Fix requested.");
        focusStatus();
      },
      onError: (err) => handleError(err, "request a fix"),
    });
  };

  const regenerate = () => {
    request.mutate(undefined, {
      onSuccess: () => {
        toast.success("New fix requested.");
        focusStatus();
      },
      onError: (err) => handleError(err, "regenerate the fix"),
    });
  };

  const confirmAccept = () => {
    if (current === null) return;
    accept.mutate(current.id, {
      onSuccess: () => toast.success("Fix accepted."),
      onError: (err) => handleError(err, "accept the fix"),
    });
  };

  const dismissProposal = () => {
    if (current === null) return;
    dismiss.mutate(current.id, {
      onSuccess: () => toast.success("Proposal dismissed."),
      onError: (err) => handleError(err, "dismiss the proposal"),
    });
  };

  const regenerateButton = (extra?: string) => (
    <Button
      type="button"
      variant="outline"
      size="sm"
      className="h-8"
      disabled={pending || atCap}
      onClick={regenerate}
    >
      {request.isPending && current !== null ? (
        <>
          <Loader2 aria-hidden="true" className="animate-spin" /> Regenerating…
        </>
      ) : (
        <>
          <RefreshCw aria-hidden="true" className="size-3.5" /> Regenerate fix
        </>
      )}
      {extra !== undefined && <span className="sr-only">{extra}</span>}
    </Button>
  );

  const capLine = atCap ? (
    <p className="text-xs text-muted-foreground tabular-nums">{CAP_REACHED_COPY(cap)}</p>
  ) : null;

  const renderProposedActions = (attempt: RemediationOut) => (
    <div className="flex flex-col gap-2">
      <Separator />
      <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
        <span className="text-xs text-muted-foreground tabular-nums">
          {used} of {cap} attempts used
        </span>
        <div className="flex flex-wrap items-center gap-2">
          {atCap ? (
            regenerateButton()
          ) : (
            <RegenerateFixDialog
              nextAttempt={attempt.attempt_number + 1}
              cap={cap}
              pending={request.isPending}
              onConfirm={regenerate}
              trigger={
                <Button type="button" variant="outline" size="sm" className="h-8" disabled={pending}>
                  <RefreshCw aria-hidden="true" className="size-3.5" /> Regenerate fix
                </Button>
              }
            />
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8"
            disabled={pending}
            onClick={dismissProposal}
          >
            {dismiss.isPending ? (
              <>
                <Loader2 aria-hidden="true" className="animate-spin" /> Dismissing…
              </>
            ) : (
              <>
                <X aria-hidden="true" className="size-3.5" /> Dismiss proposal
              </>
            )}
          </Button>
          {attempt.accept_allowed ? (
            <AcceptFixDialog
              attemptNumber={attempt.attempt_number}
              pending={accept.isPending}
              onConfirm={confirmAccept}
              trigger={
                <Button type="button" size="sm" className="h-8" disabled={pending}>
                  <Check aria-hidden="true" className="size-3.5" /> Accept fix
                </Button>
              }
            />
          ) : (
            <Button
              type="button"
              size="sm"
              className="h-8"
              disabled
              aria-describedby={ACCEPT_BLOCKED_HELPER_ID}
            >
              <Check aria-hidden="true" className="size-3.5" /> Accept fix
            </Button>
          )}
        </div>
      </div>
      {!attempt.accept_allowed && (
        <p id={ACCEPT_BLOCKED_HELPER_ID} className="text-xs text-muted-foreground">
          {ACCEPT_BLOCKED_COPY}
        </p>
      )}
      {capLine}
    </div>
  );

  const renderRegenerateOnly = () => (
    <div className="flex flex-col gap-2">
      <Separator />
      <div className="flex justify-end">{regenerateButton()}</div>
      {capLine}
    </div>
  );

  const renderPatchSections = (attempt: RemediationOut) => (
    <>
      {attempt.diff !== null && <UnifiedDiff diff={attempt.diff} path={attempt.file_path} />}
      {attempt.explanation !== null && (
        <section className="flex flex-col gap-2">
          <h3 className="text-xs font-semibold text-muted-foreground">Model explanation</h3>
          <p className="text-xs text-muted-foreground">
            AI-generated text. Treat it as a suggestion, not a security assessment.
          </p>
          {finding.category === "secrets" && (
            <Alert
              style={{
                backgroundColor: "color-mix(in oklch, var(--status-warning) 10%, transparent)",
              }}
            >
              <TriangleAlert aria-hidden="true" className="text-status-warning" />
              <AlertDescription className="text-foreground">
                Rotate this secret. The patch removes the literal from the file, but the value
                remains in git history and anywhere it was already used.
              </AlertDescription>
            </Alert>
          )}
          <ExplanationWell text={attempt.explanation} />
        </section>
      )}
      {attempt.checks.length > 0 && (
        <PatchChecksList checks={attempt.checks} thresholdSeverity={attempt.threshold_severity} />
      )}
      <RemediationProvenance attempt={attempt} />
    </>
  );

  const renderAttempt = (attempt: RemediationOut) => {
    switch (attempt.status) {
      case "queued":
      case "running":
        return (
          <div className="flex flex-col gap-4">
            <StaticChecksNotice variant="short" />
            <GeneratingRow startedAt={attempt.started_at} />
          </div>
        );
      case "proposed":
        return (
          <div className="flex flex-col gap-4">
            <StaticChecksNotice variant="full" />
            {renderPatchSections(attempt)}
            {renderProposedActions(attempt)}
          </div>
        );
      case "accepted":
        return (
          <div className="flex flex-col gap-4">
            <StaticChecksNotice variant="full" />
            {renderPatchSections(attempt)}
            <p className="text-xs text-muted-foreground tabular-nums">
              Accepted{" "}
              {formatRelative(Date.parse(attempt.decided_at ?? attempt.finished_at ?? attempt.created_at), now)}.
              Pull request creation is not available yet.
            </p>
          </div>
        );
      case "rejected":
        return (
          <div className="flex flex-col gap-4">
            <StaticChecksNotice variant="short" />
            <Alert variant="destructive">
              <AlertTitle>Rejected by patch checks</AlertTitle>
              <AlertDescription className="flex flex-col gap-1">
                <span>{describeRemediationReason(attempt.reason_code)}</span>
                {attempt.reason_code !== null && <ReasonCode code={attempt.reason_code} />}
              </AlertDescription>
            </Alert>
            {attempt.blob_sha !== null || attempt.provider !== null ? (
              <RemediationProvenance attempt={attempt} />
            ) : null}
            {renderRegenerateOnly()}
          </div>
        );
      case "failed":
        return (
          <div className="flex flex-col gap-4">
            <Alert variant="destructive">
              <AlertTitle>Generation failed</AlertTitle>
              <AlertDescription className="flex flex-col gap-1">
                <span>{describeRemediationReason(attempt.reason_code)}</span>
                {attempt.reason_code !== null && <ReasonCode code={attempt.reason_code} />}
              </AlertDescription>
            </Alert>
            <StaticChecksNotice variant="short" />
            {renderRegenerateOnly()}
          </div>
        );
      case "dismissed":
        return (
          <div className="flex flex-col gap-4">
            <p className="text-sm text-muted-foreground tabular-nums">
              You dismissed attempt {attempt.attempt_number}{" "}
              {formatRelative(Date.parse(attempt.decided_at ?? attempt.finished_at ?? attempt.created_at), now)}.
            </p>
            <StaticChecksNotice variant="short" />
            {renderRegenerateOnly()}
          </div>
        );
      default:
        return <StaticChecksNotice variant="short" />;
    }
  };

  const renderEmpty = () => (
    <div className="flex flex-col items-center gap-4 py-12 text-center">
      <FileDiff aria-hidden="true" className="size-6 text-muted-foreground" />
      {eligible ? (
        <>
          <h3 className="text-base font-semibold">No fix proposed yet</h3>
          <p className="max-w-xl text-sm text-muted-foreground">
            Ask the configured AI provider to propose a single-file patch for this finding. Only a
            redacted window of about 40 lines around the finding, plus the rule details, is sent to
            the provider.
          </p>
          {settingsQuery.data !== undefined && !aiConfigured && (
            <Alert className="w-full max-w-xl text-left">
              <AlertDescription className="flex flex-col items-start gap-2">
                <span>
                  No AI provider is configured. Add a provider and API key in Settings, then
                  propose a fix.
                </span>
                <Link
                  href="/settings#ai"
                  className="text-sm underline underline-offset-2"
                >
                  Configure AI provider
                </Link>
              </AlertDescription>
            </Alert>
          )}
          <Button
            type="button"
            size="sm"
            className="h-8"
            disabled={!aiConfigured || pending}
            onClick={propose}
          >
            {request.isPending ? (
              <>
                <Loader2 aria-hidden="true" className="animate-spin" /> Requesting…
              </>
            ) : (
              "Propose fix"
            )}
          </Button>
        </>
      ) : (
        <p className="text-sm text-muted-foreground">
          AI fixes are available for open and reopened findings.
        </p>
      )}
    </div>
  );

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <CardTitle>
            <h2 className="text-base leading-6 font-semibold">AI Fix Proposal</h2>
          </CardTitle>
          <CardDescription className="leading-5">
            Single-file patch proposed by the configured AI provider and checked by deterministic
            patch guards and a static re-scan.
          </CardDescription>
        </div>
        <div
          ref={statusRegionRef}
          tabIndex={-1}
          className="flex shrink-0 flex-col items-end gap-1 outline-none"
        >
          {current !== null && (
            <>
              <RemediationStatusBadge status={current.status} />
              <span className="text-xs text-muted-foreground tabular-nums">
                Attempt {current.attempt_number} of {cap}
              </span>
            </>
          )}
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <p aria-live="polite" className="sr-only">
          {announcement}
        </p>
        {conflict && (
          <Alert variant="destructive">
            <AlertTitle>Proposal changed</AlertTitle>
            <AlertDescription>
              This proposal changed since you loaded it. The latest state is shown below.
            </AlertDescription>
          </Alert>
        )}
        {actionError !== null && (
          <Alert variant="destructive">
            <AlertTitle>Action failed</AlertTitle>
            <AlertDescription>{actionError}</AlertDescription>
          </Alert>
        )}
        {query.isPending ? (
          <div className="flex flex-col gap-4">
            <Skeleton className="h-5 w-40" />
            <Skeleton className="h-48 w-full" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : query.isError ? (
          <QueryError
            what="AI fix proposal"
            error={query.error}
            onRetry={() => void query.refetch()}
          />
        ) : current === null ? (
          renderEmpty()
        ) : (
          <>
            {renderAttempt(current)}
            {data !== undefined && <AttemptHistory attempts={data.history} />}
          </>
        )}
      </CardContent>
    </Card>
  );
}
