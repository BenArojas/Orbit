import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ReviewAnalyticsCard } from "@/types/agentInlineCards";
import { AnalyticsInlineCard } from "./components/AnalyticsInlineCard";
import { formatAnalyticsCell } from "./domain/analyticsFormat";

const BAR_CARD: ReviewAnalyticsCard = {
  kind: "review_analytics",
  id: "card-0-analytics-1",
  title: "Average R by Playbook",
  question: "Show my average R by playbook",
  status: "available",
  view: "bar",
  sql: "SELECT playbook, AVG(realized_r) AS avg_r FROM review_trades GROUP BY playbook LIMIT 200",
  columns: [
    { key: "playbook", label: "Playbook", format: "text" },
    { key: "avg_r", label: "Avg r", format: "r_multiple" },
  ],
  rows: [
    { playbook: "lpb", avg_r: 1.45 },
    { playbook: "bo", avg_r: -0.35 },
  ],
  chart: {
    kind: "bar",
    x_key: "playbook",
    y_key: "avg_r",
    y_label: "Avg r",
    y_format: "r_multiple",
  },
  row_count: 2,
  truncated: false,
};

const LINE_CARD: ReviewAnalyticsCard = {
  kind: "review_analytics",
  id: "card-0-analytics-2",
  title: "Daily Average R",
  question: "Show daily R trend",
  status: "available",
  view: "line",
  sql: "SELECT session_date, average_r FROM review_debriefs ORDER BY session_date ASC LIMIT 200",
  columns: [
    { key: "session_date", label: "Session date", format: "date" },
    { key: "average_r", label: "Average r", format: "r_multiple" },
  ],
  rows: [
    { session_date: "2026-12-16", average_r: 0.8 },
    { session_date: "2026-12-17", average_r: -0.4 },
    { session_date: "2026-12-18", average_r: 1.6 },
  ],
  chart: {
    kind: "line",
    x_key: "session_date",
    y_key: "average_r",
    y_label: "Average r",
    y_format: "r_multiple",
  },
  row_count: 3,
  truncated: false,
};

describe("formatAnalyticsCell", () => {
  it("formats R multiples, percentages, USD, and nulls cleanly", () => {
    expect(formatAnalyticsCell(1.5, "r_multiple")).toBe("+1.50R");
    expect(formatAnalyticsCell(-0.25, "r_multiple")).toBe("-0.25R");
    expect(formatAnalyticsCell(0.625, "percent")).toBe("62.5%");
    expect(formatAnalyticsCell(-120.5, "usd")).toBe("-$120.50");
    expect(formatAnalyticsCell(null, "number")).toBe("—");
  });
});

describe("AnalyticsInlineCard", () => {
  it("renders bar chart, toggles to table, and exposes SQL disclosure", () => {
    render(<AnalyticsInlineCard card={BAR_CARD} />);
    expect(screen.getByText("Average R by Playbook")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Avg r bar chart" })).toBeInTheDocument();
    expect(screen.getByText("+1.45R")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Table" }));
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("View SQL")).toBeInTheDocument();
  });

  it("renders line chart for time-series analytics", () => {
    render(<AnalyticsInlineCard card={LINE_CARD} />);
    expect(screen.getByRole("img", { name: "Average r line chart" })).toBeInTheDocument();
    expect(screen.getByText("2026-12-16")).toBeInTheDocument();
    expect(screen.getByText("2026-12-18")).toBeInTheDocument();
  });

  it("renders unavailable note when no rows are returned", () => {
    render(
      <AnalyticsInlineCard
        card={{
          ...BAR_CARD,
          status: "unavailable",
          rows: [],
          row_count: 0,
          chart: null,
          note: "Private memory mode is enabled.",
        }}
      />,
    );
    expect(screen.getByText("Private memory mode is enabled.")).toBeInTheDocument();
  });
});
