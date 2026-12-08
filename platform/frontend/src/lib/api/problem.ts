/** RFC 9457 problem document returned by the backend (`application/problem+json`). */
export interface ProblemDocument {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  request_id?: string;
  [member: string]: unknown;
}

/** Error thrown for non-OK API responses. Carries only non-secret problem members. */
export class ApiError extends Error {
  readonly status: number;
  readonly problem: ProblemDocument | null;
  readonly retryAfterSeconds: number | null;

  constructor(status: number, problem: ProblemDocument | null, retryAfterSeconds: number | null) {
    super(problem?.detail ?? problem?.title ?? `Request failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.problem = problem;
    this.retryAfterSeconds = retryAfterSeconds;
  }

  get requestId(): string | null {
    const id = this.problem?.request_id;
    return typeof id === "string" ? id : null;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseRetryAfter(response: Response): number | null {
  const raw = response.headers.get("Retry-After");
  if (raw === null) return null;
  const seconds = Number(raw);
  return Number.isFinite(seconds) && seconds >= 0 ? seconds : null;
}

/** Builds an ApiError from a response whose body was already parsed by openapi-fetch. */
export function problemFrom(response: Response, body: unknown): ApiError {
  const problem = isRecord(body) ? (body as ProblemDocument) : null;
  return new ApiError(response.status, problem, parseRetryAfter(response));
}
