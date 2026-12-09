"use client";

import { ArrowLeft, ExternalLink, GitCommitHorizontal, RotateCcw } from "lucide-react";
import Link from "next/link";
import { toast } from "sonner";

import { QueryError } from "@/components/query-error";
import { ScanOriginLabel } from "@/components/scan-origin-label";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useFinding, useUnignoreFinding } from "@/lib/api/findings";
import { repositoryErrorMessage } from "@/lib/api/repositories";
import { formatRelative, useNow } from "@/lib/relative-time";
import { cn } from "@/lib/utils";

import { RemediationCard } from "@/components/remediation/remediation-card";

import { DetailField } from "./detail-field";
import { IgnoreFindingDialog } from "./ignore-finding-dialog";
import { FindingStatusBadge, findingStatusLabel, SeverityBadge } from "./severity";

function isSafeHttpsUrl(raw: string | null | undefined): raw is string {
  if (!raw) return false;
  try {
    return new URL(raw).protocol === "https:";
  } catch {
    return false;
  }
}

export function FindingDetailView({ findingId }: { findingId: string }) {
  const now = useNow();
  const query = useFinding(findingId);
  const unignore = useUnignoreFinding(findingId);

  if (query.isPending) {
    return (
      <div
        className="mx-auto flex w-full max-w-5xl flex-col gap-6"
        data-testid="finding-detail-skeleton"
      >
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-44 w-full" />
        <Skeleton className="h-44 w-full" />
      </div>
    );
  }

  if (query.isError) {
    return (
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-4">
        <Link
          href="/findings"
          className={cn(buttonVariants({ variant: "link", size: "sm" }), "w-fit px-0")}
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          Back to findings
        </Link>
        <QueryError what="finding details" error={query.error} onRetry={() => void query.refetch()} />
      </div>
    );
  }

  const finding = query.data;
  const canIgnore = finding.status === "open" || finding.status === "reopened";
  const canUnignore = finding.status === "ignored";
  const location =
    finding.end_line && finding.end_line !== finding.line
      ? `${finding.file_path}:${finding.line}-${finding.end_line}`
      : `${finding.file_path}:${finding.line}`;

  const handleUnignore = () => {
    unignore.mutate(
      {},
      {
        onSuccess: () => toast.success("Finding restored to active triage."),
        onError: (err) => toast.error(repositoryErrorMessage(err, "Couldn't unignore finding.")),
      },
    );
  };

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-6">
      <div className="flex flex-col gap-3">
        <Link
          href="/findings"
          className={cn(buttonVariants({ variant: "link", size: "sm" }), "w-fit px-0")}
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          Back to findings
        </Link>

        <div className="flex flex-col justify-between gap-4 md:flex-row md:items-start">
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <SeverityBadge severity={finding.severity} />
              <FindingStatusBadge status={finding.status} />
              <Badge variant="outline" className="font-mono text-xs font-normal">
                {finding.rule_id}
              </Badge>
              {finding.cwe ? (
                <Badge variant="outline" className="font-mono text-xs font-normal">
                  {finding.cwe}
                </Badge>
              ) : null}
            </div>
            <ScanOriginLabel
              mode={finding.origin?.scan_mode}
              commitSha={finding.origin?.commit_sha}
              commitSubject={finding.origin?.commit_subject}
            />
            <h1 className="text-2xl leading-8 font-semibold">{finding.rule_name}</h1>
            <p className="text-sm text-muted-foreground">
              {finding.repository_full_name} · {finding.scanner}
            </p>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2">
            {canIgnore ? (
              <IgnoreFindingDialog findingId={finding.id} ruleName={finding.rule_name} />
            ) : null}
            {canUnignore ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-8"
                disabled={unignore.isPending}
                onClick={handleUnignore}
              >
                <RotateCcw aria-hidden="true" className="size-3.5" />
                {unignore.isPending ? "Restoring…" : "Unignore"}
              </Button>
            ) : null}
          </div>
        </div>
      </div>

      {finding.status === "ignored" && finding.ignored_reason ? (
        <Alert>
          <AlertTitle>Ignored</AlertTitle>
          <AlertDescription>
            <span>{finding.ignored_reason}</span>
            {finding.ignored_at ? (
              <span className="ml-2 text-xs text-muted-foreground tabular-nums">
                ({new Date(finding.ignored_at).toLocaleString()})
              </span>
            ) : null}
          </AlertDescription>
        </Alert>
      ) : null}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>
              <h2 className="text-base leading-6 font-semibold">Location & Rule Metadata</h2>
            </CardTitle>
            <CardDescription className="leading-5">
              Source location at the scanned commit and rule classification.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <dl className="flex flex-col gap-3">
              <DetailField label="Repository">
                <Link
                  href={`/repositories/${finding.repository_id}`}
                  className="underline underline-offset-2"
                >
                  {finding.repository_full_name}
                </Link>
              </DetailField>
              <DetailField label="File & line">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="break-all font-mono text-xs">{location}</span>
                  {isSafeHttpsUrl(finding.source_url) ? (
                    <a
                      href={finding.source_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs underline underline-offset-2"
                    >
                      Open on GitHub
                      <ExternalLink aria-hidden="true" className="size-3 shrink-0" />
                    </a>
                  ) : null}
                </div>
              </DetailField>
              <DetailField label="Commit">
                <span className="inline-flex items-center gap-1.5 font-mono text-xs" title={finding.commit_sha}>
                  <GitCommitHorizontal aria-hidden="true" className="size-3.5 text-muted-foreground" />
                  {finding.commit_sha.slice(0, 7)}
                </span>
              </DetailField>
              <DetailField label="Category">{finding.category}</DetailField>
              <DetailField label="CWE">{finding.cwe ?? "—"}</DetailField>
              <DetailField label="Scanner">
                <span className="font-mono text-xs">{finding.scanner}</span>
              </DetailField>
              <DetailField label="First seen">
                <span className="tabular-nums" title={new Date(finding.first_seen_at).toLocaleString()}>
                  {new Date(finding.first_seen_at).toLocaleString()} (
                  {formatRelative(Date.parse(finding.first_seen_at), now)})
                </span>
              </DetailField>
              <DetailField label="Last seen">
                <span className="tabular-nums" title={new Date(finding.last_seen_at).toLocaleString()}>
                  {new Date(finding.last_seen_at).toLocaleString()} (
                  {formatRelative(Date.parse(finding.last_seen_at), now)})
                </span>
              </DetailField>
            </dl>
          </CardContent>
        </Card>

        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader>
              <CardTitle>
                <h2 className="text-base leading-6 font-semibold">Redacted Evidence</h2>
              </CardTitle>
              <CardDescription className="leading-5">
                Matched code snippet with secret tokens masked before storage.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <pre className="overflow-x-auto rounded-md border bg-muted/40 p-3 font-mono text-xs leading-5 whitespace-pre-wrap text-foreground">
                {finding.evidence}
              </pre>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>
                <h2 className="text-base leading-6 font-semibold">Description & Remediation</h2>
              </CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-4 text-sm leading-5">
              <div>
                <h3 className="mb-1 text-xs font-semibold text-muted-foreground">Description</h3>
                <p className="text-foreground">{finding.description}</p>
              </div>
              <div>
                <h3 className="mb-1 text-xs font-semibold text-muted-foreground">Remediation</h3>
                <p className="text-foreground">{finding.remediation}</p>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>

      <RemediationCard finding={finding} />

      <Card>
        <CardHeader>
          <CardTitle>
            <h2 className="text-base leading-6 font-semibold">Status History</h2>
          </CardTitle>
          <CardDescription className="leading-5">
            Chronological lifecycle transitions recorded by scanner runs and triage actions.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {finding.history.length === 0 ? (
            <p className="text-sm text-muted-foreground">No transitions recorded yet.</p>
          ) : (
            <ol className="flex flex-col gap-3">
              {finding.history.map((entry, idx) => (
                <li
                  key={`${entry.created_at}-${idx}`}
                  className="flex flex-col gap-1 border-b pb-3 last:border-b-0 last:pb-0"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-foreground">
                        {entry.actor === "user" ? "You" : "Scanner"}
                      </span>
                      <span className="text-muted-foreground">
                        {entry.from_status
                          ? `${findingStatusLabel(entry.from_status)} → ${findingStatusLabel(entry.to_status)}`
                          : findingStatusLabel(entry.to_status)}
                      </span>
                    </div>
                    <span
                      className="text-xs text-muted-foreground tabular-nums"
                      title={new Date(entry.created_at).toLocaleString()}
                    >
                      {new Date(entry.created_at).toLocaleString()}
                    </span>
                  </div>
                  {entry.reason ? (
                    <p className="text-xs text-muted-foreground">{entry.reason}</p>
                  ) : null}
                </li>
              ))}
            </ol>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
