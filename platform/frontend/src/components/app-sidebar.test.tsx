import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SidebarProvider } from "@/components/ui/sidebar";
import { getCsrfToken, setCsrfToken } from "@/lib/auth";
import { TooltipProvider } from "@/components/ui/tooltip";
import * as navigation from "@/lib/navigation";
import { queryClient } from "@/lib/query-client";
import { problemResponse } from "@/test-utils";

const replace = vi.fn();
const redirect = vi.fn();
let pathname = "/";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  usePathname: () => pathname,
}));

import { AppSidebar, PAGE_TITLES } from "./app-sidebar";

function renderSidebar() {
  return render(
    <TooltipProvider>
      <SidebarProvider>
        <AppSidebar email="admin@example.com" />
      </SidebarProvider>
    </TooltipProvider>,
  );
}

describe("AppSidebar", () => {
  beforeEach(() => {
    replace.mockReset();
    redirect.mockReset();
    vi.spyOn(navigation, "hardRedirect").mockImplementation(redirect);
    pathname = "/";
    setCsrfToken("csrf-abc");
  });

  it("renders exactly the six navigation links in order", () => {
    renderSidebar();
    const links = screen.getAllByRole("link").map((a) => a.textContent?.replace("Soon", "").trim());
    expect(links).toEqual([
      "Dashboard",
      "Repositories",
      "Findings",
      "Analytics",
      "Pipelines",
      "Settings",
    ]);
    expect(screen.getByRole("link", { name: /Analytics/ })).toHaveAttribute("href", "/analytics");
    expect(PAGE_TITLES["/analytics"]).toBe("Analytics");
    expect(screen.getByRole("link", { name: /Dashboard/ })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: /Findings/ })).toHaveTextContent("Findings");
    expect(screen.getByRole("link", { name: /Findings/ })).not.toHaveTextContent("Soon");
    expect(screen.getByRole("link", { name: /Pipelines/ })).toHaveTextContent("Soon");
    expect(screen.getByRole("link", { name: /Settings/ })).toHaveAttribute("href", "/settings");
  });

  it("marks only the active item with aria-current=page", () => {
    pathname = "/findings";
    renderSidebar();
    expect(screen.getByRole("link", { name: /Findings/ })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: /Dashboard/ })).not.toHaveAttribute("aria-current");
  });

  it("does not mark Dashboard active on nested paths of other items", () => {
    pathname = "/settings";
    renderSidebar();
    expect(screen.getByRole("link", { name: /Dashboard/ })).not.toHaveAttribute("aria-current");
    expect(screen.getByRole("link", { name: /Settings/ })).toHaveAttribute("aria-current", "page");
  });

  it("shows the signed-in email", () => {
    renderSidebar();
    expect(screen.getByText("admin@example.com")).toBeInTheDocument();
  });

  it("logs out with the CSRF header, drops the CSRF token and hard-navigates to /login", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const clear = vi.spyOn(queryClient, "clear");
    renderSidebar();
    await userEvent.setup().click(screen.getByRole("button", { name: "Log out" }));
    await waitFor(() => expect(redirect).toHaveBeenCalledWith("/login"));
    const request = fetchMock.mock.calls[0][0] as Request;
    expect(new URL(request.url).pathname).toBe("/api/v1/auth/logout");
    expect(request.method).toBe("POST");
    expect(request.headers.get("X-CSRF-Token")).toBe("csrf-abc");
    expect(getCsrfToken()).toBeNull();
    // FE-WR-09: clearing the cache while the authenticated layout is mounted refetches /auth/me
    // (401) and races the navigation. The full navigation drops in-memory state anyway.
    expect(clear).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("treats a 401 from logout as already signed out and lands on the reachable login form", async () => {
    window.history.pushState({}, "", "/settings");
    pathname = "/settings";
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problemResponse(401)));
    renderSidebar();
    await userEvent.setup().click(screen.getByRole("button", { name: "Log out" }));
    await waitFor(() => expect(redirect).toHaveBeenCalled());
    for (const [url] of redirect.mock.calls) {
      expect(url).toMatch(/^\/login\?reason=expired/);
    }
    expect(getCsrfToken()).toBeNull();
  });

  it("stays put and reports an error when logout fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problemResponse(500)));
    renderSidebar();
    await userEvent.setup().click(screen.getByRole("button", { name: "Log out" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Log out" })).toBeEnabled());
    expect(replace).not.toHaveBeenCalled();
    expect(redirect).not.toHaveBeenCalled();
  });
});
