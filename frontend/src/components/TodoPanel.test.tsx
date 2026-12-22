import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { TodoPanel } from "./TodoPanel";

describe("TodoPanel", () => {
  it("renders each todo with status icons", () => {
    render(
      <TodoPanel
        todos={[
          { content: "读取今日用电", status: "completed" },
          { content: "总结今日情况", status: "in_progress" },
          { content: "给出建议", status: "pending" },
        ]}
      />
    );
    const panel = screen.getByTestId("todo-panel");
    expect(panel).toHaveTextContent("读取今日用电");
    expect(screen.getByTestId("todo-item-in_progress")).toHaveTextContent("总结今日情况");
    expect(screen.getByTestId("todo-item-completed")).toHaveTextContent("✓");
    expect(screen.getByTestId("todo-item-pending")).toHaveTextContent("○");
  });

  it("renders nothing when empty", () => {
    const { container } = render(<TodoPanel todos={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
