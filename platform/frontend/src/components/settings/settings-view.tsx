"use client";

import { QueryError } from "@/components/query-error";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useSettingsOverview } from "@/lib/api/settings";

import { AIProviderSection } from "./ai-provider-section";
import { CredentialSection } from "./credential-section";
import { ScanningSection } from "./scanning-section";

function SectionSkeleton() {
  return (
    <Card data-testid="settings-skeleton">
      <CardContent className="flex flex-col gap-4">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-9 w-full" />
      </CardContent>
    </Card>
  );
}

/** Three independently-saving cards. Rendered only once metadata (never values) has loaded. */
export function SettingsView() {
  const settings = useSettingsOverview();

  if (settings.isPending) {
    return (
      <div className="flex flex-col gap-8">
        <SectionSkeleton />
        <SectionSkeleton />
        <SectionSkeleton />
      </div>
    );
  }
  if (settings.isError) {
    return <QueryError what="settings" error={settings.error} onRetry={() => void settings.refetch()} />;
  }
  const data = settings.data;
  return (
    <div className="flex flex-col gap-8">
      <CredentialSection meta={data.github} />
      <AIProviderSection data={data} />
      <ScanningSection data={data.scanning} />
    </div>
  );
}
