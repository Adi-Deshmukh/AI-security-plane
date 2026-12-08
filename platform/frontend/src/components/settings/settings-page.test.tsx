import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import SettingsPage from "@/app/(app)/settings/page";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { OneShotSecret } from "@/lib/api/settings";

import { fakeSettingsApi } from "./test-api";

const { toastSuccess } = vi.hoisted(() => ({ toastSuccess: vi.fn() }));
vi.mock("sonner", async (importOriginal) => ({
  ...(await importOriginal<typeof import("sonner")>()),
  toast: Object.assign(vi.fn(), { success: toastSuccess, error: vi.fn() }),
}));

const GITHUB_CANARY = "ghp_PAGE_CANARY_f00dfeed0123456789abcdef";
const AI_CANARY = "sk-PAGE_CANARY_deadbeef9876543210";

describe("Settings page", () => {
  it("renders the three sections with anchors in order", async () => {
    fakeSettingsApi();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <SettingsPage />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    const regions = await screen.findAllByRole("region");
    expect(regions.map((r) => r.id)).toEqual(["github", "ai", "scanning"]);
  });

  it("never renders or caches a submitted secret (component-level canary)", async () => {
    fakeSettingsApi();
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <SettingsPage />
        </TooltipProvider>
      </QueryClientProvider>,
    );

    const github = within(await screen.findByRole("region", { name: "GitHub" }));
    await userEvent.type(github.getByLabelText("Personal access token"), GITHUB_CANARY);
    await userEvent.click(github.getByRole("button", { name: "Save token" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("GitHub token saved."));

    const ai = within(screen.getByRole("region", { name: "AI provider" }));
    await userEvent.type(ai.getByLabelText("Model"), "gpt-test");
    await userEvent.type(ai.getByLabelText("API key"), AI_CANARY);
    await userEvent.click(ai.getByRole("button", { name: "Save AI settings" }));
    await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith("AI settings saved. AI API key saved."));
    await screen.findAllByText("Configured");

    const html = document.body.innerHTML;
    for (const canary of [GITHUB_CANARY, AI_CANARY]) {
      expect(html).not.toContain(canary);
      expect(JSON.stringify(client.getQueryCache().getAll().map((q) => [q.queryKey, q.state]))).not.toContain(canary);
      expect(JSON.stringify({ ...localStorage })).not.toContain(canary);
      expect(JSON.stringify({ ...sessionStorage })).not.toContain(canary);
      expect(JSON.stringify(toastSuccess.mock.calls)).not.toContain(canary);
    }
    for (const input of document.querySelectorAll("input[type=password]")) {
      expect((input as HTMLInputElement).value).toBe("");
    }
    // Any mutation still in the cache holds a spent one-shot secret, not the value.
    for (const mutation of client.getMutationCache().getAll()) {
      const vars = mutation.state.variables as OneShotSecret | { api_key?: OneShotSecret | null } | undefined;
      const secret = vars && "take" in vars ? vars : vars?.api_key;
      if (secret) expect(secret.take()).toBe("");
      expect(JSON.stringify(mutation.state)).not.toContain(GITHUB_CANARY);
      expect(JSON.stringify(mutation.state)).not.toContain(AI_CANARY);
    }
  });
});
