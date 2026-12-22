import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SubagentCard } from "./SubagentCard";

const NS_MESSAGES = [
  {
    type: "ai",
    content: "正在分析",
    metadata: { langgraph_checkpoint_ns: "task:call-1:child" },
  },
];

describe("SubagentCard", () => {
  it("groups nested messages and collapses by default", async () => {
    const { userEvent } = await import("@testing-library/user-event");
    const user = userEvent.setup();
    render(<SubagentCard namespace="task:call-1" messages={NS_MESSAGES} />);
    const card = screen.getByTestId("subagent-card");
    expect(card).toHaveTextContent("task:call-1");
    expect(screen.queryByTestId("subagent-message")).toBeNull(); // collapsed
    await user.click(screen.getByTestId("subagent-toggle"));
    expect(screen.getByTestId("subagent-message")).toHaveTextContent("正在分析");
  });
});
