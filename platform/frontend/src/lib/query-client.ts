import { QueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/api/problem";

const NO_RETRY_STATUSES = new Set([401, 403, 429]);

/** Shared singleton so the 401 handler can drop any cached data from a previous session. */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failureCount, error) => {
        if (error instanceof ApiError && NO_RETRY_STATUSES.has(error.status)) return false;
        return failureCount < 1;
      },
      refetchOnWindowFocus: false,
    },
  },
});
