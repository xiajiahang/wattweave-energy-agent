import { describe, expect, it } from "vitest";
import {
  messageText,
  namespaceOf,
  normalizeMessages,
  pairToolCalls,
  splitThink,
  splitTurns,
} from "./agentState";

describe("splitThink", () => {
  it("keeps only the answer once the think block has closed", () => {
    const result = splitThink("<think>推理过程</think>\n\n你好！");
    expect(result).toEqual({ visible: "你好！", thinking: false });
  });

  it("reports thinking while the block is still open mid-stream", () => {
    expect(splitThink("<think>推理还没结束")).toEqual({
      visible: "",
      thinking: true,
    });
  });

  it("passes through text without think blocks", () => {
    expect(splitThink("你好！")).toEqual({ visible: "你好！", thinking: false });
  });
});

describe("normalizeMessages", () => {
  it("unwraps the server envelope {type, data} into flat messages", () => {
    const flat = normalizeMessages([
      {
        type: "ai",
        data: {
          content: "今日用电 12.3 度。",
          type: "ai",
          id: "ai-final-1",
          tool_calls: [{ id: "call-1", name: "get_daily_stats", args: {} }],
        },
      },
      {
        type: "tool",
        data: {
          content: "{}",
          type: "tool",
          tool_call_id: "call-1",
          status: "success",
        },
      },
    ]);
    expect(flat[0]).toEqual({
      id: "ai-final-1",
      type: "ai",
      content: "今日用电 12.3 度。",
      tool_calls: [{ id: "call-1", name: "get_daily_stats", args: {} }],
      tool_call_id: undefined,
      status: undefined,
      metadata: undefined,
    });
    expect(messageText(flat[0])).toContain("12.3");
    expect(flat[1].tool_call_id).toBe("call-1");
    expect(flat[1].status).toBe("success");
  });

  it("passes already-flat messages through", () => {
    const flat = normalizeMessages([{ type: "human", content: "你好" }]);
    expect(messageText(flat[0])).toBe("你好");
    expect(flat[0].type).toBe("human");
  });

  it("reads the SDK-native flat wire shape {type, content, id} directly", () => {
    // the server now emits flat dicts (toMessageDict shape) for both the
    // live messages-tuple path and values — no envelope to unwrap
    const flat = normalizeMessages([
      {
        type: "AIMessageChunk",
        content: "今日用电",
        id: "lc_run--abc",
        additional_kwargs: {},
      },
    ]);
    expect(flat[0].id).toBe("lc_run--abc");
    expect(flat[0].type).toBe("AIMessageChunk");
    expect(messageText(flat[0])).toBe("今日用电");
  });

  it("surfaces checkpoint namespace metadata from either level", () => {
    const flat = normalizeMessages([
      { type: "ai", data: { content: "x" }, metadata: { langgraph_checkpoint_ns: "task:call-1:child" } },
    ]);
    expect(namespaceOf(flat[0])).toBe("task:call-1");
  });
});

describe("messageText", () => {
  it("joins string content", () => {
    expect(messageText({ content: "你好" })).toBe("你好");
  });
  it("joins content blocks", () => {
    expect(
      messageText({
        content: [
          { type: "text", text: "a" },
          { type: "text", text: "b" },
        ],
      })
    ).toBe("a\nb");
  });
});

describe("pairToolCalls", () => {
  it("marks running until a tool message arrives", () => {
    const calls = pairToolCalls([
      {
        type: "ai",
        tool_calls: [{ id: "c1", name: "get_daily_stats", args: {} }],
      },
    ]);
    expect(calls).toEqual([
      { id: "c1", name: "get_daily_stats", args: {}, status: "running" },
    ]);
  });

  it("marks success/error from tool messages", () => {
    const calls = pairToolCalls([
      {
        type: "ai",
        tool_calls: [
          { id: "c1", name: "a", args: {} },
          { id: "c2", name: "b", args: {} },
        ],
      },
      { type: "tool", tool_call_id: "c1", content: "ok", status: "success" },
      { type: "tool", tool_call_id: "c2", content: "boom", status: "error" },
    ]);
    expect(calls.map((c) => c.status)).toEqual(["success", "error"]);
  });

  it("carries the paired tool result content for detail rendering", () => {
    const calls = pairToolCalls([
      { type: "ai", tool_calls: [{ id: "c1", name: "a", args: {} }] },
      { type: "tool", tool_call_id: "c1", content: '{"ok":1}', status: "success" },
    ]);
    expect(calls[0].result).toBe('{"ok":1}');
  });
});

describe("namespaceOf", () => {
  it("returns null at root", () => {
    expect(namespaceOf({ metadata: { langgraph_checkpoint_ns: "" } })).toBeNull();
    expect(namespaceOf({})).toBeNull();
  });
  it("returns the first namespace segment for subgraph messages", () => {
    expect(
      namespaceOf({ metadata: { langgraph_checkpoint_ns: "task:call-1:abc" } })
    ).toBe("task:call-1");
  });
  it("falls back to checkpoint_ns (astream messages-mode metadata key)", () => {
    expect(
      namespaceOf({ metadata: { checkpoint_ns: "task:call-2:xyz" } })
    ).toBe("task:call-2");
    expect(namespaceOf({ metadata: { checkpoint_ns: "" } })).toBeNull();
  });
});

describe("splitTurns", () => {
  it("splits turns at human messages and keeps their text", () => {
    const turns = splitTurns([
      { type: "human", content: "你好", id: "h1" },
      { type: "ai", content: "你好！" },
      { type: "human", content: "再见", id: "h2" },
    ]);
    expect(turns).toHaveLength(2);
    expect(turns[0]).toMatchObject({ key: "h1", humanText: "你好", answer: "你好！" });
    expect(turns[1].humanText).toBe("再见");
  });

  it("keeps interim text and tool calls in the process; last plain text is the answer", () => {
    const turns = splitTurns([
      {
        type: "ai",
        content: "我来查一下。",
        tool_calls: [{ id: "c1", name: "get_daily_stats", args: {} }],
      },
      { type: "tool", tool_call_id: "c1", content: '{"kwh":12.3}', status: "success" },
      { type: "ai", content: "今日用电 12.3 度。" },
    ]);
    expect(turns[0].items).toEqual([
      { kind: "text", text: "我来查一下。" },
      {
        kind: "tool",
        call: {
          id: "c1",
          name: "get_daily_stats",
          args: {},
          status: "success",
          result: '{"kwh":12.3}',
        },
      },
    ]);
    expect(turns[0].answer).toBe("今日用电 12.3 度。");
  });

  it("orders text before its own tool calls and keeps multi-call order (observed defect)", () => {
    const turns = splitTurns([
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
    ]);
    expect(turns[0].items.map((item) => item.kind)).toEqual(["text", "tool", "tool"]);
    expect(
      turns[0].items.map((item) => (item.kind === "tool" ? item.call.name : ""))
    ).toEqual(["", "get_plant_snapshot", "get_plant_properties"]);
  });

  it("demotes streamed answer text once tool calls arrive on the same message", () => {
    const before = splitTurns([{ type: "ai", content: "答案候选" }]);
    expect(before[0].answer).toBe("答案候选");
    expect(before[0].items).toEqual([]);

    const after = splitTurns([
      { type: "ai", content: "答案候选", tool_calls: [{ id: "c1", name: "t", args: {} }] },
      { type: "tool", tool_call_id: "c1", content: "r" },
    ]);
    expect(after[0].answer).toBeUndefined();
    expect(after[0].items).toEqual([
      { kind: "text", text: "答案候选" },
      { kind: "tool", call: { id: "c1", name: "t", args: {}, status: "success", result: "r" } },
    ]);
  });

  it("counts think blocks and flags unclosed ones", () => {
    const turns = splitTurns([
      {
        type: "ai",
        content: "<think>推理一</think><think>推理二</think>过程文本。",
        tool_calls: [{ id: "c1", name: "t", args: {} }],
      },
      { type: "ai", content: "<think>推理三还没闭合" },
    ]);
    expect(turns[0].thinkCount).toBe(3);
    expect(turns[0].thinking).toBe(true);
    expect(turns[0].answer).toBeUndefined();
    expect(turns[0].items.map((item) => item.kind)).toEqual(["text", "tool"]);
  });

  it("leaves a tool-free text turn without process items", () => {
    const turns = splitTurns([{ type: "ai", content: "**今日** 用电平稳" }]);
    expect(turns[0].items).toEqual([]);
    expect(turns[0].answer).toBe("**今日** 用电平稳");
  });
});
