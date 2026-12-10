import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CalendarHeatmap } from "./calendar-heatmap";
import { DivergingBars, type DailyBucket } from "./diverging-bars";
import { DotPlot } from "./dot-plot";
import { MatrixHeatmap } from "./matrix-heatmap";
import { rampStep, rampTextClass, roundedBarPath } from "./scales";
import { StackedBar } from "./stacked-bar";
import { TopRules } from "./top-rules";

function days(
  n: number,
  fill: (i: number) => Partial<DailyBucket> = () => ({}),
): DailyBucket[] {
  const start = Date.UTC(2026, 8, 12);
  return Array.from({ length: n }, (_, i) => ({
    date: new Date(start + i * 86_400_000).toISOString().slice(0, 10),
    scans: 0,
    new: 0,
    fixed: 0,
    reopened: 0,
    ...fill(i),
  }));
}

describe("scales", () => {
  it("maps counts onto ramp steps 0..4", () => {
    expect(rampStep(0, 10)).toBe(0);
    expect(rampStep(1, 10)).toBe(1);
    expect(rampStep(10, 10)).toBe(4);
    expect(rampTextClass(4)).toContain("text-background");
    expect(rampTextClass(1)).toContain("text-foreground");
  });

  it("rounds only the outer end of a bar", () => {
    expect(roundedBarPath(0, 0, 10, 20, 4, "top")).toContain("Q");
    expect(roundedBarPath(0, 0, 10, 0, 4, "top")).toBe("");
  });
});

describe("CalendarHeatmap", () => {
  const data = days(90, (i) => ({
    scans: i === 83 ? 3 : i === 84 ? 0 : i === 85 ? 1 : 0,
  }));

  it("renders one labelled cell per day with the ramp", () => {
    render(<CalendarHeatmap data={data} />);
    const cells = screen.getAllByTestId("calendar-cell");
    expect(cells).toHaveLength(90);
    // index 83 = 4 Dec 2026, 84 = 5 Dec, 85 = 6 Dec
    const max = screen.getByLabelText("3 scans on 4 Dec");
    expect(max.getAttribute("class")).toContain("fill-chart-1");
    expect(
      screen.getByLabelText("No scans on 5 Dec").getAttribute("class"),
    ).toContain("fill-muted");
    expect(screen.getByLabelText("1 scan on 6 Dec")).toBeInTheDocument();
  });

  it("has a hidden table of active days", () => {
    render(<CalendarHeatmap data={data} />);
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(3); // header + 2 active days
  });
});

describe("MatrixHeatmap", () => {
  it("renders repository rows, severity headers and labelled cells", () => {
    const rows = [
      {
        repository_id: "r1",
        repository_full_name: "acme/api",
        critical: 0,
        high: 2,
        medium: 0,
        low: 1,
        info: 0,
        total: 3,
      },
      {
        repository_id: "r2",
        repository_full_name: "acme/web",
        critical: 1,
        high: 0,
        medium: 0,
        low: 0,
        info: 0,
        total: 1,
      },
    ];
    render(<MatrixHeatmap rows={rows} />);
    for (const label of ["Critical", "High", "Medium", "Low", "Info"]) {
      expect(
        screen.getByRole("columnheader", { name: label }),
      ).toBeInTheDocument();
    }
    expect(screen.getAllByRole("rowheader")).toHaveLength(2);
    const cell = screen.getByLabelText("acme/api: 2 high");
    expect(cell).toHaveTextContent("2");
    expect(screen.getByLabelText("acme/api: 0 critical")).toHaveTextContent("");
  });
});

describe("DivergingBars", () => {
  const data = days(30, (i) =>
    i === 29 ? { scans: 1, new: 3, fixed: 2, reopened: 1 } : {},
  );

  it("has a hidden table with one row per day", () => {
    render(<DivergingBars data={data} />);
    const table = screen.getByRole("table");
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((h) => h.textContent);
    expect(headers).toEqual(["Date", "New", "Fixed", "Reopened"]);
    expect(within(table).getAllByRole("row")).toHaveLength(31);
  });

  it("shows a tooltip with the day's three values on hover", () => {
    render(<DivergingBars data={data} />);
    fireEvent.mouseEnter(screen.getAllByTestId("bar-hit")[29]);
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveTextContent("11 Oct");
    expect(tip).toHaveTextContent("New3");
    expect(tip).toHaveTextContent("Fixed2");
    expect(tip).toHaveTextContent("Reopened1");
  });

  it("labels every series in the legend", () => {
    render(<DivergingBars data={data} />);
    const legend = screen.getByTestId("legend");
    expect(legend).toHaveTextContent("New");
    expect(legend).toHaveTextContent("Fixed");
    expect(legend).toHaveTextContent("Reopened");
  });
});

describe("StackedBar", () => {
  it("draws only non-zero segments but lists every segment in the legend", () => {
    render(
      <StackedBar
        caption="Scan outcomes"
        segments={[
          {
            key: "ok",
            label: "Completed",
            count: 4,
            className: "bg-status-ok",
          },
          {
            key: "err",
            label: "Failed",
            count: 0,
            className: "bg-status-error",
          },
        ]}
      />,
    );
    expect(screen.getAllByTestId("stacked-segment")).toHaveLength(1);
    const legend = screen.getByTestId("legend");
    expect(legend).toHaveTextContent("Completed4");
    expect(legend).toHaveTextContent("Failed0");
  });
});

describe("DotPlot", () => {
  const points = [
    {
      finished_at: "2026-12-01T10:00:00Z",
      duration_seconds: 40,
      mode: "full" as const,
      repository_full_name: "acme/api",
    },
    {
      finished_at: "2026-12-02T10:00:00Z",
      duration_seconds: 12,
      mode: "incremental" as const,
      repository_full_name: "acme/web",
    },
  ];

  it("encodes mode by shape and draws a labelled median", () => {
    const { container } = render(
      <DotPlot
        points={points}
        median={42}
        start="2026-11-11T00:00:00Z"
        end="2026-12-10T12:00:00Z"
      />,
    );
    const marks = container.querySelectorAll("[data-testid='dot']");
    expect(marks).toHaveLength(2);
    expect(marks[0].getAttribute("class")).toContain("fill-foreground");
    expect(marks[1].getAttribute("class")).toContain("fill-background");
    expect(screen.getByText("median 42s")).toBeInTheDocument();
  });

  it("draws no median line when median is null", () => {
    render(
      <DotPlot
        points={points}
        median={null}
        start="2026-11-11"
        end="2026-12-10"
      />,
    );
    expect(screen.queryByText(/^median/)).not.toBeInTheDocument();
  });
});

describe("TopRules", () => {
  it("lists rules in order with counts", () => {
    render(
      <TopRules
        rules={[
          { rule_id: "R-B", rule_name: "Bee", count: 5 },
          { rule_id: "R-A", rule_name: "Ay", count: 2 },
        ]}
      />,
    );
    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("Bee");
    expect(items[0]).toHaveTextContent("R-B");
    expect(items[0]).toHaveTextContent("5");
  });
});
