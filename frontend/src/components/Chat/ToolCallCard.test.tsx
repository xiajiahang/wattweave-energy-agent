import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ToolCallCard } from "./ToolCallCard";

describe("ToolCallCard", () => {
  it("shows running state and cannot expand", () => {
    render(
      <ToolCallCard
        call={{ id: "c1", name: "get_daily_stats", args: { period: "day" }, status: "running" }}
      />
    );
    expect(screen.getByTestId("tool-call-card")).toHaveTextContent("get_daily_stats");
    expect(screen.getByTestId("tool-call-status")).toHaveTextContent("Running");
    expect(screen.getByTestId("tool-call-toggle")).toBeDisabled();
  });

  it("shows success and error states", () => {
    const { rerender } = render(
      <ToolCallCard call={{ id: "c1", name: "a", args: {}, status: "success" }} />
    );
    expect(screen.getByTestId("tool-call-status")).toHaveTextContent("Completed");
    rerender(<ToolCallCard call={{ id: "c1", name: "a", args: {}, status: "error" }} />);
    expect(screen.getByTestId("tool-call-status")).toHaveTextContent("Failed");
  });

  it("expands raw JSON input/output after completion", () => {
    render(
      <ToolCallCard
        call={{
          id: "c1",
          name: "get_plant_statistics",
          args: { start: "2026-09-20T00:00:00+08:00" },
          status: "success",
          result: '{"pvEnergy": 9.6}',
        }}
      />
    );
    expect(screen.queryByTestId("tool-call-detail")).toBeNull();
    fireEvent.click(screen.getByTestId("tool-call-toggle"));
    const detail = screen.getByTestId("tool-call-detail");
    expect(detail).toHaveTextContent("Input");
    expect(detail).toHaveTextContent("2026-09-20T00:00:00+08:00");
    expect(detail).toHaveTextContent("Output");
    expect(detail).toHaveTextContent("pvEnergy");
  });

  it("omits the output section while there is no result", () => {
    render(<ToolCallCard call={{ id: "c1", name: "a", args: {}, status: "success" }} />);
    fireEvent.click(screen.getByTestId("tool-call-toggle"));
    expect(screen.getByTestId("tool-call-detail")).not.toHaveTextContent("Output");
  });
});
