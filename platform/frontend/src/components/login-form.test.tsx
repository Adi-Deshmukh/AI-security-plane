import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getCsrfToken, setCsrfToken } from "@/lib/auth";
import { jsonResponse, problemResponse } from "@/test-utils";

const replace = vi.fn();
let nextParam: string | null = null;

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => ({ get: (key: string) => (key === "next" ? nextParam : null) }),
}));

import { LoginForm } from "./login-form";

async function submit(email = "admin@example.com", password = "hunter2-hunter2") {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Log in" }));
}

describe("LoginForm", () => {
  beforeEach(() => {
    replace.mockReset();
    nextParam = null;
    setCsrfToken(null);
  });

  it("renders a password-type field and no signup or remember-me affordance", () => {
    render(<LoginForm />);
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "password");
    expect(screen.getByLabelText("Email")).toHaveAttribute("type", "email");
    expect(screen.queryByText(/remember/i)).toBeNull();
    expect(screen.queryByText(/sign up|create account/i)).toBeNull();
  });

  it("posts credentials to /api/v1/auth/login, stores the CSRF token and goes to /", async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ email: "admin@example.com", csrf_token: "tok" }));
    vi.stubGlobal("fetch", fetchMock);
    render(<LoginForm />);
    await submit();
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
    const request = fetchMock.mock.calls[0][0] as Request;
    expect(new URL(request.url).pathname).toBe("/api/v1/auth/login");
    expect(request.method).toBe("POST");
    expect(await request.json()).toEqual({ email: "admin@example.com", password: "hunter2-hunter2" });
    expect(getCsrfToken()).toBe("tok");
  });

  it.each([
    ["/settings", "/settings"],
    ["//evil.example", "/"],
    ["https://evil.example", "/"],
    [null, "/"],
  ])("navigates for next=%s to %s", async (next, expected) => {
    nextParam = next;
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ email: "a@b.co", csrf_token: "t" })));
    render(<LoginForm />);
    await submit();
    await waitFor(() => expect(replace).toHaveBeenCalledWith(expected));
  });

  it("shows the generic error on 401 and clears the password but keeps the email", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problemResponse(401, { detail: "nope" })));
    render(<LoginForm />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Incorrect email or password. Check both and try again.",
    );
    expect(screen.getByLabelText("Password")).toHaveValue("");
    expect(screen.getByLabelText("Email")).toHaveValue("admin@example.com");
    expect(replace).not.toHaveBeenCalled();
  });

  it.each([
    ["61", "Too many failed attempts. Try again in 2 minutes."],
    ["60", "Too many failed attempts. Try again in 1 minute."],
    ["1", "Too many failed attempts. Try again in 1 minute."],
    ["0", "Too many failed attempts. Try again in 1 minute."],
  ])("rounds Retry-After %s up to whole minutes on 429", async (retryAfter, copy) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problemResponse(429, {}, { "Retry-After": retryAfter })));
    render(<LoginForm />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(copy);
    expect(screen.getByRole("button", { name: /log in/i })).toBeDisabled();
  });

  it("shows the network error copy when the server cannot be reached", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    render(<LoginForm />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Can't reach the server. Check that the backend is running, then try again.",
    );
  });

  it("shows the session error copy on a 403", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(problemResponse(403)));
    render(<LoginForm />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Your session has expired. Log in again to continue.",
    );
  });
});
