import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Turn } from "../../state/agentState";
import { ProcessBlock } from "./ProcessBlock";

const turnWith = (overrides: Partial<Turn>): Turn => ({
  key: "t1",
  items: [],
  thinkCount: 0,
  thinking: false,
  ...overrides,
});

describe("ProcessBlock", () => {
  it("is expanded while the turn has no answer (running)", () => {
    render(<ProcessBlock turn={turnWith({ items: [{ kind: "text", text: "我来查一下。" }] })} />);
    expect(screen.getByTestId("process-block")).toHaveTextContent("我来查一下。");
  });

  it("auto-collapses once the answer exists and expands on click", () => {
    render(
      <ProcessBlock
        turn={turnWith({
          items: [{ kind: "text", text: "我来查一下。" }],
          answer: "今日用电 12.3 度。",
        })}
      />
    );
    expect(screen.queryByTestId("process-block")).toBeNull();
    fireEvent.click(screen.getByTestId("process-chip"));
    expect(screen.getByTestId("process-block")).toHaveTextContent("我来查一下。");
    fireEvent.click(screen.getByTestId("process-chip"));
    expect(screen.queryByTestId("process-block")).toBeNull();
  });

  it("keeps the user's explicit override when the answer arrives later", () => {
    const { rerender } = render(
      <ProcessBlock turn={turnWith({ items: [{ kind: "text", text: "查一下" }] })} />
    );
    fireEvent.click(screen.getByTestId("process-chip")); // explicit collapse while running
    rerender(
      <ProcessBlock
        turn={turnWith({ items: [{ kind: "text", text: "查一下" }], answer: "答案" })}
      />
    );
    expect(screen.queryByTestId("process-block")).toBeNull(); // override survived
    fireEvent.click(screen.getByTestId("process-chip"));
    expect(screen.getByTestId("process-block")).toHaveTextContent("查一下");
  });

  it("summarizes think/tool counts and duration, omitting zero segments", () => {
    render(
      <ProcessBlock
        turn={turnWith({
          thinkCount: 2,
          items: [
            { kind: "tool", call: { id: "c1", name: "a", args: {}, status: "success" } },
            { kind: "tool", call: { id: "c2", name: "b", args: {}, status: "success" } },
          ],
          answer: "答案",
        })}
        durationSeconds={14.2}
      />
    );
    const chip = screen.getByTestId("process-chip");
    expect(chip).toHaveTextContent("2 steps");
    expect(chip).toHaveTextContent("2 tool calls");
    expect(chip).toHaveTextContent("14s");
  });

  it("shows a bare label when there is nothing to count and omits sub-second durations", () => {
    render(
      <ProcessBlock
        turn={turnWith({ items: [{ kind: "text", text: "x" }], answer: "答案" })}
        durationSeconds={0.4}
      />
    );
    expect(screen.getByTestId("process-chip")).toHaveTextContent("Execution details");
    expect(screen.getByTestId("process-chip")).not.toHaveTextContent("秒");
  });
});
