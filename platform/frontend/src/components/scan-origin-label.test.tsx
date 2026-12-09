import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ScanOriginLabel } from "./scan-origin-label";

const SHA = "0123456789abcdef0123456789abcdef01234567";

describe("ScanOriginLabel", () => {
  it("labels an incremental scan with its short commit and subject", () => {
    render(<ScanOriginLabel mode="incremental" commitSha={SHA} commitSubject="fix: escape input" />);
    const label = screen.getByTestId("scan-origin-label");
    expect(label).toHaveTextContent("Incremental");
    expect(label).toHaveTextContent("0123456");
    expect(label).toHaveTextContent("fix: escape input");
    expect(label).toHaveAttribute("title", `${SHA}\nfix: escape input`);
  });

  it("renders untrusted subject text literally", () => {
    render(
      <ScanOriginLabel mode="incremental" commitSha={SHA} commitSubject={'<img src=x onerror="1">'} />,
    );
    expect(screen.getByText('<img src=x onerror="1">')).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });

  it("renders nothing for full scans or a missing commit", () => {
    const { container, rerender } = render(<ScanOriginLabel mode="full" commitSha={SHA} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<ScanOriginLabel mode="incremental" commitSha={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
