import { Lock, LockOpen } from "lucide-react";

import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import type { ConnectionStatusName, ScanStatusName } from "@/lib/api/repositories";

export function ConnectionStatusBadge({ status }: { status: ConnectionStatusName }) {
  switch (status) {
    case "connected":
      return <StatusBadge tone="ok">Connected</StatusBadge>;
    case "access_denied":
      return <StatusBadge tone="warning">Access denied</StatusBadge>;
    case "token_missing":
      return <StatusBadge tone="warning">Token missing</StatusBadge>;
    case "not_found":
      return <StatusBadge tone="error">Not found</StatusBadge>;
    case "error":
      return <StatusBadge tone="error">Connection error</StatusBadge>;
  }
}

export function ScanStatusBadge({ status }: { status: ScanStatusName }) {
  switch (status) {
    case "not_scanned":
      return <StatusBadge tone="neutral">Not scanned</StatusBadge>;
  }
}

export function VisibilityBadge({ isPrivate }: { isPrivate: boolean }) {
  return (
    <Badge variant="outline" className="gap-1 font-normal">
      {isPrivate ? (
        <>
          <Lock aria-hidden="true" className="size-3" />
          Private
        </>
      ) : (
        <>
          <LockOpen aria-hidden="true" className="size-3" />
          Public
        </>
      )}
    </Badge>
  );
}

export function PermissionBadges({ canRead, canWrite }: { canRead: boolean; canWrite: boolean }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Badge variant="outline" className="font-normal">
        {canRead ? "Read" : "No read"}
      </Badge>
      <Badge variant="outline" className="font-normal">
        {canWrite ? "Write (PR)" : "Read-only"}
      </Badge>
    </div>
  );
}
