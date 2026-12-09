import type { components } from "./api/schema";

export type Severity = components["schemas"]["Severity"];
export type FindingStatus = components["schemas"]["FindingStatus"];

export const SEVERITIES = [
  "critical",
  "high",
  "medium",
  "low",
  "info",
] as const satisfies readonly Severity[];

// Exhaustiveness check against generated OpenAPI Severity union.
const _SEVERITY_CHECK: Record<Severity, true> = {
  critical: true,
  high: true,
  medium: true,
  low: true,
  info: true,
};
void _SEVERITY_CHECK;

export const FINDING_STATUSES = [
  "open",
  "reopened",
  "fixed",
  "removed",
  "ignored",
] as const satisfies readonly FindingStatus[];

const _STATUS_CHECK: Record<FindingStatus, true> = {
  open: true,
  reopened: true,
  fixed: true,
  removed: true,
  ignored: true,
};
void _STATUS_CHECK;

export const DEFAULT_ACTIVE_STATUSES: readonly FindingStatus[] = ["open", "reopened"];

export const KNOWN_SCANNERS = ["aiscp-llm", "aiscp-pattern-rules"] as const;

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const RULE_ID_RE = /^[A-Za-z0-9_.:-]{1,64}$/;
const SCANNER_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const POSITIVE_INT_RE = /^[1-9]\d{0,5}$/;

const SEVERITY_SET = new Set<string>(SEVERITIES);
const STATUS_SET = new Set<string>(FINDING_STATUSES);

export interface FindingFilters {
  repositoryId?: string;
  severities: Severity[];
  statuses: FindingStatus[];
  ruleId?: string;
  scanner?: string;
  newInScan?: string;
  page: number;
}

export interface FindingsApiQuery {
  repository_id?: string;
  severity?: Severity[];
  status?: FindingStatus[];
  rule_id?: string;
  scanner?: string;
  new_in_scan?: string;
  page: number;
  page_size: number;
}

type SearchParamsLike = Pick<URLSearchParams, "get" | "getAll" | "has">;

function normalizeParams(input: SearchParamsLike | string): SearchParamsLike {
  if (typeof input === "string") {
    return new URLSearchParams(input.startsWith("?") ? input.slice(1) : input);
  }
  return input;
}

export function parseFindingFilters(input: SearchParamsLike | string): FindingFilters {
  const params = normalizeParams(input);

  const rawRepoId = params.get("repository_id")?.trim() ?? "";
  const repositoryId = UUID_RE.test(rawRepoId) ? rawRepoId.toLowerCase() : undefined;

  const rawSeverities = new Set(
    params
      .getAll("severity")
      .map((v) => v.trim().toLowerCase())
      .filter((v) => SEVERITY_SET.has(v)),
  );
  const severities = SEVERITIES.filter((s) => rawSeverities.has(s));

  const rawStatuses = new Set(
    params
      .getAll("status")
      .map((v) => v.trim().toLowerCase())
      .filter((v) => STATUS_SET.has(v)),
  );
  const statuses = FINDING_STATUSES.filter((s) => rawStatuses.has(s));

  const rawRuleId = params.get("rule_id")?.trim() ?? "";
  const ruleId = RULE_ID_RE.test(rawRuleId) ? rawRuleId : undefined;

  const rawScanner = params.get("scanner")?.trim() ?? "";
  const scanner = SCANNER_RE.test(rawScanner) ? rawScanner : undefined;

  const rawNewInScan = params.get("new_in_scan")?.trim() ?? "";
  const newInScan = UUID_RE.test(rawNewInScan) ? rawNewInScan.toLowerCase() : undefined;

  const rawPage = params.get("page")?.trim() ?? "";
  const page = POSITIVE_INT_RE.test(rawPage) ? Number.parseInt(rawPage, 10) : 1;

  return {
    ...(repositoryId ? { repositoryId } : {}),
    severities,
    statuses,
    ...(ruleId ? { ruleId } : {}),
    ...(scanner ? { scanner } : {}),
    ...(newInScan ? { newInScan } : {}),
    page,
  };
}

export function serializeFindingFilters(filters: FindingFilters): URLSearchParams {
  const params = new URLSearchParams();

  if (filters.repositoryId && UUID_RE.test(filters.repositoryId)) {
    params.set("repository_id", filters.repositoryId.toLowerCase());
  }

  const sevSet = new Set(filters.severities);
  for (const s of SEVERITIES) {
    if (sevSet.has(s)) params.append("severity", s);
  }

  const statusSet = new Set(filters.statuses);
  for (const st of FINDING_STATUSES) {
    if (statusSet.has(st)) params.append("status", st);
  }

  if (filters.ruleId && RULE_ID_RE.test(filters.ruleId.trim())) {
    params.set("rule_id", filters.ruleId.trim());
  }

  if (filters.scanner && SCANNER_RE.test(filters.scanner.trim())) {
    params.set("scanner", filters.scanner.trim());
  }

  if (filters.newInScan && UUID_RE.test(filters.newInScan)) {
    params.set("new_in_scan", filters.newInScan.toLowerCase());
  }

  if (filters.page > 1 && Number.isInteger(filters.page)) {
    params.set("page", String(filters.page));
  }

  return params;
}

export function toApiQuery(filters: FindingFilters, pageSize = 25): FindingsApiQuery {
  return {
    ...(filters.repositoryId ? { repository_id: filters.repositoryId } : {}),
    ...(filters.severities.length > 0 ? { severity: [...filters.severities] } : {}),
    ...(filters.statuses.length > 0 ? { status: [...filters.statuses] } : {}),
    ...(filters.ruleId ? { rule_id: filters.ruleId } : {}),
    ...(filters.scanner ? { scanner: filters.scanner } : {}),
    ...(filters.newInScan ? { new_in_scan: filters.newInScan } : {}),
    page: filters.page >= 1 ? filters.page : 1,
    page_size: pageSize,
  };
}
