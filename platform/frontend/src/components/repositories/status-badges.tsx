import { Lock, LockOpen } from "lucide-react";

import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import type {
  CiStatusName,
  ConnectionStatusName,
  ScanStatusName,
} from "@/lib/api/repositories";

export function ConnectionStatusBadge({ status }: { status: ConnectionStatusName }) {
  switch (status) {
    case "connected":
      return <StatusBadge tone="done">Connected</StatusBadge>;
    case "access_denied":
      return <StatusBadge tone="warning">Access denied</StatusBadge>;
    case "token_missing":
      return <StatusBadge tone="warning">Token missing</StatusBadge>;
    case "token_invalid":
      return <StatusBadge tone="error">Token rejected</StatusBadge>;
    case "not_found":
      return <StatusBadge tone="error">Not found</StatusBadge>;
    case "error":
      return <StatusBadge tone="error">Connection error</StatusBadge>;
  }
}

export function ScanStatusBadge({
  status,
  cancelRequestedAt,
  errorCount,
  aiDegraded,
}: {
  status: ScanStatusName | string;
  cancelRequestedAt?: string | null;
  errorCount?: number;
  /** AI analysis did not run for this completed scan (quick task 261209-0o7). */
  aiDegraded?: boolean;
}) {
  switch (status) {
    case "not_scanned":
      return <StatusBadge tone="neutral">Not scanned</StatusBadge>;
    case "pending":
      return <StatusBadge tone="progress">Pending</StatusBadge>;
    case "running":
      if (cancelRequestedAt) {
        return <StatusBadge tone="neutral">Cancelling…</StatusBadge>;
      }
      return <StatusBadge tone="progress">Running</StatusBadge>;
    case "completed":
      if (aiDegraded || (errorCount && errorCount > 0)) {
        return <StatusBadge tone="warning">Completed with errors</StatusBadge>;
      }
      return <StatusBadge tone="ok">Completed</StatusBadge>;
    case "failed":
      return <StatusBadge tone="error">Failed</StatusBadge>;
    case "cancelled":
      return <StatusBadge tone="neutral">Cancelled</StatusBadge>;
    default:
      return <StatusBadge tone="neutral">{status}</StatusBadge>;
  }
}

/** GitHub Actions push-scan trigger state (quick 261210-1uq). */
export function CiStatusBadge({ status }: { status: CiStatusName }) {
  switch (status) {
    case "installed":
      return <StatusBadge tone="done">Push scans: on</StatusBadge>;
    case "failed":
      return <StatusBadge tone="error">Push scans: failed</StatusBadge>;
    case "not_installed":
      return <StatusBadge tone="neutral">Push scans: not set up</StatusBadge>;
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

const WRITE_UNKNOWN_HINT = "Write access: unknown — verified when a PR is opened (Phase 5).";

/**
 * `canWrite` is the token's capability, not the user's role (WR-01). `null` means GitHub does
 * not expose it (fine-grained PAT / GitHub App token): shown as unknown, never as write access.
 */
export function PermissionBadges({
  canRead,
  canWrite,
}: {
  canRead: boolean;
  canWrite: boolean | null;
}) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Badge variant="outline" className="font-normal">
        {canRead ? "Read" : "No read"}
      </Badge>
      {canWrite === null ? (
        <Badge variant="outline" className="font-normal" title={WRITE_UNKNOWN_HINT}>
          Write: unknown
        </Badge>
      ) : (
        <Badge variant="outline" className="font-normal">
          {canWrite ? "Write (PR)" : "Read-only"}
        </Badge>
      )}
    </div>
  );
}
