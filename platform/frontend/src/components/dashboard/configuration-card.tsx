"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { QueryError } from "@/components/query-error";
import { CredentialStateBadge, type CredentialState, credentialState } from "@/components/settings/status-badge";
import { PROVIDER_SHORT } from "@/components/settings/options";
import { StatusBadge } from "@/components/status-badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { type SettingsOverview, useSettingsOverview } from "@/lib/api/settings";
import { cn } from "@/lib/utils";

function ConfigRow({
  label,
  href,
  linkLabel,
  meta,
  children,
}: {
  label: string;
  href: string;
  linkLabel: string;
  meta?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div data-config-row className="flex items-center justify-between gap-4">
      <div className="flex min-w-0 flex-col">
        <span className="text-sm leading-5">{label}</span>
        {meta}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {children}
        <Link href={href} className={cn(buttonVariants({ variant: "link", size: "sm" }), "px-0")}>
          {linkLabel}
        </Link>
      </div>
    </div>
  );
}

/** AI is usable only when both a provider config and a decryptable key exist. */
function aiState(data: SettingsOverview): CredentialState {
  const key = credentialState(data.ai_api_key);
  if (key === "reenter") return "reenter";
  return data.ai_provider && key === "configured" ? "configured" : "not_configured";
}

function Rows({ data }: { data: SettingsOverview }) {
  const provider = data.ai_provider;
  const keyMissing = provider !== null && !data.ai_api_key.configured;
  return (
    <>
      <ConfigRow label="GitHub token" href="/settings#github" linkLabel="Configure GitHub">
        <CredentialStateBadge state={credentialState(data.github)} />
      </ConfigRow>
      <ConfigRow
        label="AI provider"
        href="/settings#ai"
        linkLabel="Configure AI"
        meta={
          provider ? (
            <span className="truncate font-mono text-xs leading-4 text-muted-foreground">
              {`${PROVIDER_SHORT[provider.provider]} · ${provider.model}`}
              {keyMissing ? <span className="font-sans"> (API key not saved)</span> : null}
            </span>
          ) : null
        }
      >
        <CredentialStateBadge state={aiState(data)} />
      </ConfigRow>
      <ConfigRow label="Scanning preferences" href="/settings#scanning" linkLabel="Configure scanning">
        {data.scanning.customized ? (
          <StatusBadge tone="ok">Customized</StatusBadge>
        ) : (
          <StatusBadge tone="neutral">Using defaults</StatusBadge>
        )}
      </ConfigRow>
    </>
  );
}

function RowSkeleton() {
  return (
    <div data-testid="config-row-skeleton" className="flex items-center justify-between gap-4">
      <Skeleton className="h-5 w-32" />
      <Skeleton className="h-5 w-24" />
    </div>
  );
}

export function ConfigurationCard() {
  const settings = useSettingsOverview();
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2 className="text-base leading-6 font-semibold">Configuration</h2>
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {settings.isPending ? (
          <>
            <RowSkeleton />
            <RowSkeleton />
            <RowSkeleton />
          </>
        ) : settings.isError ? (
          <QueryError what="settings" error={settings.error} onRetry={() => void settings.refetch()} />
        ) : (
          <Rows data={settings.data} />
        )}
      </CardContent>
    </Card>
  );
}
