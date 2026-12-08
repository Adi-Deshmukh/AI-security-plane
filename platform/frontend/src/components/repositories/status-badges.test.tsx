import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ConnectionStatusBadge, PermissionBadges } from "./status-badges";

describe("PermissionBadges (WR-01: token capability, not user role)", () => {
  it("shows write access only when the token is known to write", () => {
    render(<PermissionBadges canRead canWrite />);
    expect(screen.getByText("Write (PR)")).toBeInTheDocument();
  });

  it("shows read-only when the token cannot write", () => {
    render(<PermissionBadges canRead canWrite={false} />);
    expect(screen.getByText("Read-only")).toBeInTheDocument();
    expect(screen.queryByText("Write (PR)")).not.toBeInTheDocument();
  });

  it("shows an unknown write capability as unknown, never as write access", () => {
    render(<PermissionBadges canRead canWrite={null} />);
    expect(screen.getByText("Write: unknown")).toBeInTheDocument();
    expect(screen.queryByText("Write (PR)")).not.toBeInTheDocument();
    expect(screen.queryByText("Read-only")).not.toBeInTheDocument();
    expect(screen.getByText("Write: unknown")).toHaveAttribute(
      "title",
      "Write access: unknown — verified when a PR is opened (Phase 5).",
    );
  });
});

describe("ConnectionStatusBadge", () => {
  it("names a rejected token in plain words", () => {
    render(<ConnectionStatusBadge status="token_invalid" />);
    expect(screen.getByText("Token rejected")).toBeInTheDocument();
  });
});
