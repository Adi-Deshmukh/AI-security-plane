import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { findingDetailKey } from "@/lib/api/findings";
import { jsonResponse, problemResponse } from "@/test-utils";

import {
  type RemediationListOut,
  isActiveRemediation,
  isConflict,
  remediationRefetchInterval,
  remediationsKey,
  useAcceptRemediation,
  useDismissRemediation,
  useRequestRemediation,
} from "./remediations";
import { ApiError } from "./problem";

const FINDING_ID = "01970000-0000-7000-8000-000000000301";
const REMEDIATION_ID = "01970000-0000-7000-8000-000000000401";

function sampleList(status: string | null): RemediationListOut {
  return {
    current:
      status === null
        ? null
        : ({ id: REMEDIATION_ID, status } as RemediationListOut["current"]),
    history: [],
    attempts_used: 1,
    attempt_cap: 5,
    eligible: true,
  };
}

function makeWrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client }, children);
  };
}

describe("remediation helpers & hooks", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("isActiveRemediation is true only for queued and running", () => {
    expect(isActiveRemediation("queued")).toBe(true);
    expect(isActiveRemediation("running")).toBe(true);
    expect(isActiveRemediation("proposed")).toBe(false);
    expect(isActiveRemediation("rejected")).toBe(false);
    expect(isActiveRemediation(null)).toBe(false);
    expect(isActiveRemediation(undefined)).toBe(false);
  });

  it("remediationRefetchInterval polls at 2000ms only while the current attempt is active", () => {
    expect(remediationRefetchInterval(undefined)).toBe(false);
    expect(remediationRefetchInterval(sampleList(null))).toBe(false);
    expect(remediationRefetchInterval(sampleList("proposed"))).toBe(false);
    expect(remediationRefetchInterval(sampleList("running"))).toBe(2000);
    expect(remediationRefetchInterval(sampleList("queued"))).toBe(2000);
  });

  it("keys a remediation list by finding", () => {
    expect(remediationsKey(FINDING_ID)).toEqual(["remediations", "finding", FINDING_ID]);
  });

  it("request, accept and dismiss post to their endpoints and invalidate both queries", async () => {
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (req: Request) => {
        urls.push(`${req.method} ${new URL(req.url).pathname}`);
        return jsonResponse(sampleList("queued"));
      }),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invSpy = vi.spyOn(client, "invalidateQueries");

    const request = renderHook(() => useRequestRemediation(FINDING_ID), {
      wrapper: makeWrapper(client),
    });
    await act(async () => {
      await request.result.current.mutateAsync();
    });

    const accept = renderHook(() => useAcceptRemediation(FINDING_ID), {
      wrapper: makeWrapper(client),
    });
    await act(async () => {
      await accept.result.current.mutateAsync(REMEDIATION_ID);
    });

    const dismiss = renderHook(() => useDismissRemediation(FINDING_ID), {
      wrapper: makeWrapper(client),
    });
    await act(async () => {
      await dismiss.result.current.mutateAsync(REMEDIATION_ID);
    });

    expect(urls).toEqual([
      `POST /api/v1/findings/${FINDING_ID}/remediations`,
      `POST /api/v1/remediations/${REMEDIATION_ID}/accept`,
      `POST /api/v1/remediations/${REMEDIATION_ID}/dismiss`,
    ]);
    expect(invSpy).toHaveBeenCalledWith({ queryKey: remediationsKey(FINDING_ID) });
    expect(invSpy).toHaveBeenCalledWith({ queryKey: findingDetailKey(FINDING_ID) });
  });

  it("isConflict is true only for a 409 ApiError", () => {
    expect(isConflict(new ApiError(409, { status: 409 }, null))).toBe(true);
    expect(isConflict(new ApiError(422, { status: 422 }, null))).toBe(false);
    expect(isConflict(new Error("boom"))).toBe(false);
    expect(isConflict(null)).toBe(false);
  });

  it("a 409 from accept surfaces the problem detail", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => problemResponse(409, { detail: "This proposal changed." })),
    );
    const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
    const { result } = renderHook(() => useAcceptRemediation(FINDING_ID), {
      wrapper: makeWrapper(client),
    });
    await expect(result.current.mutateAsync(REMEDIATION_ID)).rejects.toMatchObject({
      status: 409,
    });
  });
});
