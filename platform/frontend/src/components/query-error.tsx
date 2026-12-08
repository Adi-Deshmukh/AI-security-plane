import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/problem";

/** Inline destructive alert for a failed query: next step, "Retry loading", request id if known. */
export function QueryError({
  what,
  error,
  onRetry,
}: {
  what: string;
  error: unknown;
  onRetry: () => void;
}) {
  const requestId = error instanceof ApiError ? error.requestId : null;
  return (
    <Alert variant="destructive">
      <AlertDescription className="flex flex-col items-start gap-2">
        <span>{`Couldn't load ${what}. Retry, or check that the backend is running.`}</span>
        {requestId ? <span className="font-mono text-xs leading-4">Request {requestId}</span> : null}
        <Button type="button" variant="outline" size="sm" onClick={onRetry}>
          Retry loading
        </Button>
      </AlertDescription>
    </Alert>
  );
}
