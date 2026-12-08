import { FolderGit2 } from "lucide-react";

import { Card, CardContent } from "@/components/ui/card";

/** Honest empty state: repository connection does not exist yet, so there is no call to action. */
export function RepositoriesEmpty() {
  return (
    <Card className="md:col-span-2 xl:col-span-3">
      <CardContent className="flex flex-col items-center gap-2 py-12 text-center">
        <FolderGit2 aria-hidden="true" className="size-6 text-muted-foreground" />
        <h2 className="text-base leading-6 font-semibold">No repositories yet</h2>
        <p className="max-w-md text-sm leading-5 text-muted-foreground">
          Connecting GitHub repositories arrives in Phase 2. Save a GitHub token in Settings now so
          it&apos;s ready.
        </p>
      </CardContent>
    </Card>
  );
}
