import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { jsonResponse, problemResponse, renderWithClient } from "@/test-utils";

import { CancelScanButton } from "./cancel-scan-button";
import { sampleScan } from "./test-api";

const { toastSuccess, toastError, toastInfo } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  toastInfo: vi.fn(),
}));

vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), {
    success: toastSuccess,
    error: toastError,
    info: toastInfo,
  }),
}));

describe("CancelScanButton", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    toastSuccess.mockClear();
    toastError.mockClear();
    toastInfo.mockClear();
  });

  it("renders nothing for completed, failed, or cancelled scans", () => {
    for (const status of ["completed", "failed", "cancelled"] as const) {
      const { unmount } = renderWithClient(
        <CancelScanButton scan={sampleScan({ status, counts: null })} />,
      );
      expect(screen.queryByRole("button", { name: /Cancel/i })).toBeNull();
      unmount();
    }
  });

  it("renders disabled Cancelling… directly when cancel_requested_at is already set on running scan", () => {
    renderWithClient(
      <CancelScanButton
        scan={sampleScan({
          status: "running",
          cancel_requested_at: "2026-12-08T12:04:00Z",
          counts: null,
        })}
      />,
    );
    const btn = screen.getByRole("button", { name: "Cancelling…" });
    expect(btn).toBeDisabled();
  });

  it("dismisses dialog without sending a request", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    renderWithClient(<CancelScanButton scan={sampleScan({ status: "pending", counts: null })} />);

    await userEvent.click(screen.getByRole("button", { name: "Cancel scan" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText("Cancel this scan?")).toBeInTheDocument();
    expect(
      within(dialog).getByText(/no partial findings are kept/i),
    ).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Keep running" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("disables buttons while in flight, prevents double-click POSTs, and toasts Scan cancelled on 200", async () => {
    let resolveFetch!: (res: Response) => void;
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveFetch = resolve;
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const scan = sampleScan({ status: "pending", counts: null });
    renderWithClient(<CancelScanButton scan={scan} />);

    await userEvent.click(screen.getByRole("button", { name: "Cancel scan" }));
    const dialog = await screen.findByRole("alertdialog");
    const confirmBtn = within(dialog).getByRole("button", { name: "Confirm cancel" });

    await userEvent.dblClick(confirmBtn);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(confirmBtn).toBeDisabled();
    expect(screen.getByRole("button", { name: "Cancel scan", hidden: true })).toBeDisabled();

    resolveFetch(jsonResponse({ ...scan, status: "cancelled" }, 200));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("Scan cancelled."));
  });

  it("shows Cancellation requested and switches to disabled Cancelling… on 202", async () => {
    const scan = sampleScan({ status: "running", counts: null });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(
          { ...scan, cancel_requested_at: "2026-12-08T12:04:00Z" },
          202,
        ),
      ),
    );
    renderWithClient(<CancelScanButton scan={scan} />);

    await userEvent.click(screen.getByRole("button", { name: "Cancel scan" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm cancel" }));

    await waitFor(() => expect(toastInfo).toHaveBeenCalledWith("Cancellation requested."));
    expect(await screen.findByRole("button", { name: "Cancelling…" })).toBeDisabled();
  });

  it("surfaces 409 problem detail via toast.error", async () => {
    const scan = sampleScan({ status: "pending", counts: null });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        problemResponse(409, { detail: "Scan already completed and cannot be cancelled." }),
      ),
    );
    renderWithClient(<CancelScanButton scan={scan} />);

    await userEvent.click(screen.getByRole("button", { name: "Cancel scan" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm cancel" }));

    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith("Scan already completed and cannot be cancelled."),
    );
  });
});
