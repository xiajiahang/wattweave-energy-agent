import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MessageList } from "./MessageList";
import { answer, trend } from '../../state/presentation.fixtures';

HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };

describe("MessageList", () => {
  it("streams text after a UI tool before the next manifest arrives, then reconciles without duplication", () => {
    const presentations = { answers: { answer: { ...answer, status: 'GENERATING' as const,
      blocks: [answer.blocks[1]] } }, components: { chart: trend } };
    const initial = [
      { type: 'human', id: 'human', content: 'SOC 变化' },
      { type: 'ai', id: 'query', content: '取数过程', tool_calls: [{id:'q',name:'get_plant_timeseries'}] },
      { type: 'tool', tool_call_id: 'q', content: '{}' },
      { type: 'ai', id: 'chart-call', content: '', tool_calls: [{id:'call-1',name:'present_energy_trend'}] },
      { type: 'tool', tool_call_id: 'call-1', content: '{}' },
    ];
    const props = { onRetry: () => undefined, loading: true, presentations };
    const { rerender } = render(<MessageList {...props} messages={initial} />);
    rerender(<MessageList {...props} messages={[...initial, {type:'ai',id:'tail',content:'SOC 从 **80%'}]} />);
    expect(screen.getByTestId('message-assistant')).toHaveTextContent('SOC 从');
    expect(screen.getByTestId('message-assistant')).not.toHaveTextContent('取数过程');
    const messages = [...initial, {type:'ai',id:'tail',content:'SOC 从 **80% 降到 20%**。'}];
    rerender(<MessageList {...props} messages={messages} />);
    expect(screen.getByTestId('message-assistant')).toHaveTextContent('80% 降到 20%');
    expect(screen.queryByRole('button', {name:'Copy response'})).toBeNull();
    rerender(<MessageList {...props} loading={false} messages={messages} presentations={{...presentations,
      answers: {answer: {...presentations.answers.answer,status:'COMPLETE',revision:4,blocks:[answer.blocks[1],
        {kind:'text',block_id:'saved-tail',order:2,message_id:'tail'}]}}}} />);
    expect(screen.getAllByText(/SOC 从/)).toHaveLength(1);
    expect(screen.getByRole('button', {name:'Copy response'})).toBeVisible();
  });
  it("rates only a completed answer with a stable message ID", async () => {
    const onRate = vi.fn().mockResolvedValue(undefined);
    render(<MessageList
      messages={[{ type: "human", content: "Frage" }, { type: "ai", id: "answer-1", content: "Antwort" }]}
      onRetry={() => undefined} onRate={onRate} onRemove={vi.fn()}
      feedback={[]} />);
    fireEvent.click(screen.getByRole("button", { name: "Good response" }));
    await waitFor(() => expect(onRate).toHaveBeenCalledWith("answer-1", "up"));
  });
  it("toggles an existing rating off and switches to the other rating", async () => {
    const onRate = vi.fn().mockResolvedValue(undefined);
    const onRemove = vi.fn().mockResolvedValue(undefined);
    const props = {
      messages: [{ type: "human" as const, content: "Frage" },
        { type: "ai" as const, id: "answer-1", content: "Antwort" }],
      onRetry: () => undefined, onRate, onRemove,
    };
    const { rerender } = render(<MessageList {...props} feedback={[
      { assistant_message_id: "answer-1", rating: "up", comment: null, updated_at: "now" }
    ]} />);
    expect(screen.getByRole("button", { name: "Good response" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Good response" }));
    await waitFor(() => expect(onRemove).toHaveBeenCalledWith("answer-1"));
    fireEvent.click(screen.getByRole("button", { name: "Bad response" }));
    await waitFor(() => expect(onRate).toHaveBeenCalledWith("answer-1", "down"));
    await waitFor(() => expect(screen.getByRole("dialog")).toBeVisible());
    fireEvent.click(screen.getByRole("button", { name: "Incorrect or incomplete" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Details (optional)" }), { target: { value: "Wrong time period" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit feedback" }));
    await waitFor(() => expect(onRate).toHaveBeenCalledWith("answer-1", "down", "Incorrect or incomplete — Wrong time period"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    rerender(<MessageList {...props} feedback={[
      { assistant_message_id: "answer-1", rating: "down", comment: null, updated_at: "now" }
    ]} />);
    expect(screen.getByRole("button", { name: "Bad response" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByRole("textbox", { name: /补充反馈/ })).toBeNull();
  });
  it("hides copy for the streaming answer while retaining copy on completed turns", () => {
    const messages = [
      { type: "human", id: "u1", content: "First" },
      { type: "ai", id: "a1", content: "Completed answer" },
      { type: "human", id: "u2", content: "Next" },
      { type: "ai", id: "a2", content: "Partial answer" },
    ];
    const { rerender } = render(<MessageList messages={messages} loading onRetry={() => undefined} />);
    expect(screen.getAllByRole("button", { name: "Copy response" })).toHaveLength(1);
    rerender(<MessageList messages={messages} loading={false} onRetry={() => undefined} />);
    expect(screen.getAllByRole("button", { name: "Copy response" })).toHaveLength(2);
  });
  it("renders user and assistant bubbles", () => {
    render(
      <MessageList
        messages={[
          { type: "human", content: "你好" },
          { type: "ai", content: "**今日** 用电平稳" },
        ]}
        onRetry={() => undefined}
      />
    );
    expect(screen.getByTestId("message-user")).toHaveTextContent("你好");
    expect(screen.getByTestId("message-assistant")).toHaveTextContent("今日");
  });

  it("renders partial markdown mid-stream without crashing", () => {
    render(
      <MessageList messages={[{ type: "ai", content: "今日用电 **12." }]} onRetry={() => undefined} />
    );
    expect(screen.getByTestId("message-assistant")).toHaveTextContent("今日用电");
  });

  it("renders lists and a scrollable GFM table", () => {
    const { container } = render(
      <MessageList messages={[{ type: "ai", content: "1. 发电\n2. 用电\n\n| 指标 | 数值 |\n| --- | ---: |\n| 发电 | 12 kWh |" }]} onRetry={() => undefined} />
    );
    expect(container.querySelector("ol li")).toHaveTextContent("发电");
    expect(container.querySelector("table th")).toHaveTextContent("指标");
    expect(container.querySelector("table")).toHaveClass("answer-table");
    expect(container.querySelector("table td:last-child")).toHaveStyle({ textAlign: "right" });
    expect(container.querySelector("table")?.parentElement).toHaveClass("overflow-x-auto");
  });

  it("renders turns in order: user bubble, process block, answer", () => {
    render(
      <MessageList
        messages={[
          { type: "human", content: "第一问" },
          { type: "ai", content: "第一答" },
          { type: "human", content: "第二问" },
          { type: "ai", content: "第二答" },
        ]}
        onRetry={() => undefined}
      />
    );
    const users = screen.getAllByTestId("message-user");
    const assistants = screen.getAllByTestId("message-assistant");
    expect(users).toHaveLength(2);
    expect(assistants).toHaveLength(2);
    expect(users[0]).toHaveTextContent("第一问");
    expect(assistants[1]).toHaveTextContent("第二答");
  });

  it("collapses the process into a chip once the answer streams; tool result stays hidden", () => {
    const { container } = render(
      <MessageList
        messages={[
          { type: "ai", content: "查一下", tool_calls: [{ id: "c1", name: "t" }] },
          { type: "tool", tool_call_id: "c1", content: '{"total_kwh": 12.3}' },
          { type: "ai", content: "今日用电 12.3 度。" },
        ]}
        onRetry={() => undefined}
      />
    );
    expect(screen.getByTestId("process-chip")).toHaveTextContent("1 tool call");
    expect(screen.queryByTestId("tool-call-card")).toBeNull();
    expect(container.textContent).not.toContain('{"total_kwh"');
    expect(container.textContent).not.toContain("查一下");
    expect(screen.getByTestId("message-assistant")).toHaveTextContent("今日用电");

    // expanding the chip mounts the tool row; the result stays hidden
    fireEvent.click(screen.getByTestId("process-chip"));
    const card = screen.getByTestId("tool-call-card");
    const bubble = screen.getByTestId("message-assistant");
    expect(card.compareDocumentPosition(bubble) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.textContent).not.toContain('{"total_kwh"');
  });

  it("keeps interim text above its own tool calls inside the block (observed ordering defect)", () => {
    render(
      <MessageList
        messages={[
          {
            type: "ai",
            content: "我来帮您排查一下。",
            tool_calls: [
              { id: "c1", name: "get_plant_snapshot", args: {} },
              { id: "c2", name: "get_plant_properties", args: {} },
            ],
          },
          { type: "tool", tool_call_id: "c1", content: "r1" },
          { type: "tool", tool_call_id: "c2", content: "r2" },
        ]}
        onRetry={() => undefined}
      />
    );
    // running turn (no answer) → block auto-expanded
    const content = screen.getByTestId("process-block").textContent ?? "";
    const textAt = content.indexOf("我来帮您排查一下。");
    const firstToolAt = content.indexOf("get_plant_snapshot");
    const secondToolAt = content.indexOf("get_plant_properties");
    expect(textAt).toBeGreaterThanOrEqual(0);
    expect(textAt).toBeLessThan(firstToolAt);
    expect(firstToolAt).toBeLessThan(secondToolAt);
  });

  it("demotes streamed answer text into the process block when a tool call arrives", () => {
    const { rerender } = render(
      <MessageList messages={[{ type: "ai", content: "答案候选" }]} onRetry={() => undefined} />
    );
    expect(screen.getByTestId("message-assistant")).toHaveTextContent("答案候选");

    rerender(
      <MessageList
        messages={[
          { type: "ai", content: "答案候选", tool_calls: [{ id: "c1", name: "t" }] },
          { type: "tool", tool_call_id: "c1", content: "r" },
        ]}
        onRetry={() => undefined}
      />
    );
    expect(screen.queryByTestId("message-assistant")).toBeNull();
    expect(screen.getByTestId("process-block")).toHaveTextContent("答案候选");
  });

  it("hides model reasoning and shows a thinking hint while it streams", () => {
    const { rerender } = render(
      <MessageList
        messages={[{ type: "ai", content: "<think>推理中…还没结束" }]}
        onRetry={() => undefined}
      />
    );
    expect(screen.queryByText(/推理中/)).toBeNull();
    expect(screen.getByTestId("thinking-hint")).toHaveTextContent("Thinking");

    rerender(
      <MessageList
        messages={[{ type: "ai", content: "<think>推理</think>你好！" }]}
        onRetry={() => undefined}
      />
    );
    expect(screen.queryByTestId("thinking-hint")).toBeNull();
    expect(screen.getByTestId("message-assistant")).toHaveTextContent("你好！");
  });

  it("shows an error card with retry when error is set", () => {
    let retried = "";
    render(
      <MessageList
        messages={[{ type: "human", content: "hi" }]}
        error="boom"
        lastUserText="hi"
        onRetry={(text) => {
          retried = text;
        }}
      />
    );
    expect(screen.getByTestId("error-card")).toHaveTextContent("boom");
    fireEvent.click(screen.getByTestId("error-retry"));
    expect(retried).toBe("hi");
  });

  it("does not offer immediate retry while cost is unverified", () => {
    render(
      <MessageList
        messages={[]}
        error={'HTTP 429: {"detail":{"code":"COST_UNVERIFIED","message":"AI 助手暂时不可用，请稍后再试。"}}'}
        onRetry={() => undefined}
      />
    );
    expect(screen.getByTestId("error-card")).toHaveTextContent("temporarily unavailable");
    expect(screen.queryByTestId("error-retry")).toBeNull();
  });
});
