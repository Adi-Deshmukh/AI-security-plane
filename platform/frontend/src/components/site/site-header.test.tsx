import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

let pathname = "/product/how-it-works";

vi.mock("next/navigation", () => ({
  usePathname: () => pathname,
}));

import { SiteHeader } from "./site-header";

describe("SiteHeader", () => {
  it("links the public pages and routes sign-in and get-started to the existing /login page", () => {
    pathname = "/product/how-it-works";
    render(<SiteHeader />);

    const links = screen.getAllByRole("link");
    const byName = new Map(links.map((a) => [a.textContent?.trim(), a.getAttribute("href")]));
    expect(byName.get("Product")).toBe("/product");
    expect(byName.get("How it works")).toBe("/product/how-it-works");
    expect(byName.get("Architecture")).toBe("/product/architecture");
    expect(byName.get("Sign in")).toBe("/login");
    expect(byName.get("Get started")).toBe("/login");

    // Desktop nav marks the current public page for assistive tech.
    const current = links.find((a) => a.getAttribute("aria-current") === "page");
    expect(current?.textContent?.trim()).toBe("How it works");
  });

  it("exposes an open-menu control for small screens", () => {
    pathname = "/product";
    render(<SiteHeader />);
    expect(screen.getByRole("button", { name: "Open menu" })).toBeInTheDocument();
  });
});
