import { describe, expect, it } from "vitest";

import {
  parseFindingFilters,
  serializeFindingFilters,
  toApiQuery,
} from "./findings-filters";

const REPO_UUID = "01970000-0000-7000-8000-000000000101";
const SCAN_UUID = "01970000-0000-7000-8000-000000000201";

describe("findings-filters", () => {
  it("parses valid parameters into canonical severity/status order with dedupe", () => {
    const parsed = parseFindingFilters(
      `severity=high&severity=critical&severity=high&status=open&repository_id=${REPO_UUID.toUpperCase()}&new_in_scan=${SCAN_UUID}&rule_id=INJ-EVAL-PY&scanner=aiscp-pattern-rules&page=2`,
    );

    expect(parsed).toEqual({
      repositoryId: REPO_UUID,
      severities: ["critical", "high"],
      statuses: ["open"],
      ruleId: "INJ-EVAL-PY",
      scanner: "aiscp-pattern-rules",
      newInScan: SCAN_UUID,
      page: 2,
    });
  });

  it("silently drops invalid enum, UUID, integer, and injection-like values", () => {
    const parsed = parseFindingFilters(
      "severity=urgent&severity=low&status=deleted&repository_id=../x&new_in_scan=1+OR+1%3D1&page=-3&rule_id=%3Cscript%3E&scanner=Bad%20Scanner!",
    );
    expect(parsed).toEqual({
      severities: ["low"],
      statuses: [],
      page: 1,
    });

    expect(parseFindingFilters("page=abc").page).toBe(1);
    expect(parseFindingFilters("page=0").page).toBe(1);
  });

  it("round-trips canonical inputs cleanly and omits defaults", () => {
    const empty = serializeFindingFilters(parseFindingFilters(""));
    expect(empty.toString()).toBe("");

    const input = `repository_id=${REPO_UUID}&severity=critical&severity=medium&status=open&status=reopened&rule_id=SEC-AWS-KEY&scanner=aiscp-pattern-rules&new_in_scan=${SCAN_UUID}&page=3`;
    const roundTripped = serializeFindingFilters(parseFindingFilters(input));
    expect(roundTripped.toString()).toBe(input);

    const pageOne = serializeFindingFilters({
      severities: [],
      statuses: ["open"],
      page: 1,
    });
    expect(pageOne.toString()).toBe("status=open");
  });

  it("maps FindingFilters to backend snake_case query object", () => {
    const query = toApiQuery(
      {
        repositoryId: REPO_UUID,
        severities: ["critical"],
        statuses: ["open", "reopened"],
        ruleId: "INJ-EVAL-PY",
        scanner: "aiscp-pattern-rules",
        newInScan: SCAN_UUID,
        page: 2,
      },
      50,
    );
    expect(query).toEqual({
      repository_id: REPO_UUID,
      severity: ["critical"],
      status: ["open", "reopened"],
      rule_id: "INJ-EVAL-PY",
      scanner: "aiscp-pattern-rules",
      new_in_scan: SCAN_UUID,
      page: 2,
      page_size: 50,
    });
  });
});
