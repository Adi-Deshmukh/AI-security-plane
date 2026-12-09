import { Suspense } from "react";

import { FindingsView } from "@/components/findings/findings-view";
import { Skeleton } from "@/components/ui/skeleton";

export default function FindingsPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto flex w-full max-w-7xl flex-col gap-4">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      }
    >
      <FindingsView />
    </Suspense>
  );
}
