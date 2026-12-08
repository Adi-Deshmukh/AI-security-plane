"use client";

import { KeyRound, Loader2, ShieldCheck } from "lucide-react";
import Link from "next/link";

import { CredentialStateBadge, credentialState } from "@/components/settings/status-badge";
import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  type GitHubTokenValidationOut,
  repositoryErrorMessage,
  useValidateGitHubToken,
} from "@/lib/api/repositories";
import { type CredentialMetadata } from "@/lib/api/settings";
import { cn } from "@/lib/utils";

const TOKEN_TYPE_LABELS: Record<NonNullable<GitHubTokenValidationOut["token_type"]>, string> = {
  fine_grained: "Fine-grained PAT",
  classic: "Classic PAT",
  oauth: "OAuth token",
  unknown: "GitHub token",
};

function formatExpiration(expiresAt: string | null | undefined): string {
  if (!expiresAt) return "No expiration header";
  const parsed = new Date(expiresAt);
  if (Number.isNaN(parsed.getTime())) return expiresAt;
  return `Expires ${parsed.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
  })}`;
}

export function ValidationSummary({ result }: { result: GitHubTokenValidationOut }) {
  if (result.valid) {
    return (
      <div
        data-testid="github-validation-result"
        className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/40 px-3 py-2 text-xs leading-4"
      >
        <StatusBadge tone="ok">Valid</StatusBadge>
        {result.login ? (
          <span className="font-mono font-semibold text-foreground">@{result.login}</span>
        ) : null}
        {result.token_type ? (
          <span className="text-foreground">{TOKEN_TYPE_LABELS[result.token_type]}</span>
        ) : null}
        <span className="text-muted-foreground tabular-nums">
          {formatExpiration(result.expires_at)}
        </span>
        {result.scopes && result.scopes.length > 0 ? (
          <span className="font-mono text-muted-foreground">
            Scopes: {result.scopes.join(", ")}
          </span>
        ) : null}
      </div>
    );
  }

  return (
    <Alert variant="destructive" data-testid="github-validation-result">
      <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
        <span>{result.detail ?? "GitHub token validation failed."}</span>
        <Link href="/settings#github" className={cn(buttonVariants({ variant: "link", size: "sm" }), "h-auto p-0")}>
          Update token in Settings
        </Link>
      </AlertDescription>
    </Alert>
  );
}

export function GitHubConnectionCard({
  githubMeta,
  loading,
}: {
  githubMeta: CredentialMetadata | undefined;
  loading: boolean;
}) {
  const validate = useValidateGitHubToken();

  const state = githubMeta ? credentialState(githubMeta) : "not_configured";
  const canValidate = state === "configured";

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <CardTitle className="flex items-center gap-2">
            <KeyRound aria-hidden="true" className="size-4 text-muted-foreground" />
            <h2 className="text-base leading-6 font-semibold">GitHub Access</h2>
          </CardTitle>
          <CardDescription className="leading-5">
            Validate the stored personal access token on the backend before discovering or importing repositories.
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {loading || !githubMeta ? (
            <Skeleton className="h-5 w-24" />
          ) : (
            <CredentialStateBadge state={state} />
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!canValidate || validate.isPending}
            onClick={() => validate.mutate()}
          >
            {validate.isPending ? (
              <>
                <Loader2 aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />
                Validating…
              </>
            ) : (
              <>
                <ShieldCheck aria-hidden="true" className="size-4" />
                Validate token
              </>
            )}
          </Button>
          <Link href="/settings#github" className={buttonVariants({ variant: "link", size: "sm" })}>
            Configure token
          </Link>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {state === "not_configured" && !loading ? (
          <Alert>
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>No GitHub personal access token is configured yet. Add one in Settings to discover and connect repositories.</span>
              <Link href="/settings#github" className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
                Go to Settings
              </Link>
            </AlertDescription>
          </Alert>
        ) : null}
        {state === "reenter" ? (
          <Alert variant="warning">
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>The stored GitHub token cannot be decrypted with the current encryption keys. Re-enter it in Settings.</span>
              <Link href="/settings#github" className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
                Re-enter token
              </Link>
            </AlertDescription>
          </Alert>
        ) : null}
        {validate.isError ? (
          <Alert variant="destructive">
            <AlertDescription>
              {repositoryErrorMessage(validate.error, "Could not validate GitHub token.")}
            </AlertDescription>
          </Alert>
        ) : null}
        {validate.data ? <ValidationSummary result={validate.data} /> : null}
      </CardContent>
    </Card>
  );
}
