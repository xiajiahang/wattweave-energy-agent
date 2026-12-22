/** Structural mirrors of the agent state reaching the UI.
 *
 * Deliberately loose over the SDK's Message type: components depend on
 * these helpers, not on SDK type drift (spec §5.2 待验证项 R1). Consumers tolerate absent
 * todo state in runs without task planning.
 */

export interface Todo {
  content: string;
  status: "pending" | "in_progress" | "completed";
}

export interface ToolCallView {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: "running" | "success" | "error";
  result?: unknown;
}

export interface AgentMessage {
  id?: string;
  type?: string;
  content?: unknown;
  tool_calls?: Array<{
    id?: string;
    name?: string;
    args?: Record<string, unknown>;
  }>;
  tool_call_id?: string;
  status?: string;
  metadata?: Record<string, unknown>;
}

export function normalizeMessage(raw: unknown): AgentMessage {
  if (typeof raw !== "object" || raw === null) return {};
  const msg = raw as Record<string, unknown>;
  // The legacy protocol streams `message_to_dict` envelopes
  // `{"type", "data"}` and the SDK keeps them as-is (probe finding);
  // content and message fields live under `data`.
  const data = (
    typeof msg.data === "object" && msg.data !== null ? msg.data : msg
  ) as Record<string, unknown>;
  return {
    id: (msg.id ?? data.id) as string | undefined,
    type: (msg.type ?? data.type) as string | undefined,
    content: data.content,
    tool_calls: data.tool_calls as AgentMessage["tool_calls"],
    tool_call_id: data.tool_call_id as string | undefined,
    status: data.status as string | undefined,
    metadata: (msg.metadata ?? data.metadata) as Record<string, unknown> | undefined,
  };
}

export function normalizeMessages(raws: unknown[]): AgentMessage[] {
  return raws.map(normalizeMessage);
}

/** Splits reasoning-model output: `<think>…</think>` blocks are internal.
 *
 * Some OpenAI-compatible reasoning models inline their chain of thought
 * in `content`. While the block is still open mid-stream there is no
 * answer to show yet — callers render a thinking hint instead.
 */
export function splitThink(text: string): {
  visible: string;
  thinking: boolean;
} {
  const close = text.lastIndexOf("</think>");
  if (close !== -1) {
    return { visible: text.slice(close + "</think>".length).trim(), thinking: false };
  }
  if (text.includes("<think>")) {
    return { visible: "", thinking: true };
  }
  return { visible: text, thinking: false };
}

export function messageText(message: AgentMessage): string {
  const content = message.content;
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content
      .map((block) =>
        typeof block === "object" && block !== null && "text" in block
          ? String((block as { text: unknown }).text)
          : ""
      )
      .join("\n");
  }
  return "";
}

export function pairToolCalls(messages: AgentMessage[]): ToolCallView[] {
  const results = new Map<string, { status: "success" | "error"; result: unknown }>();
  for (const message of messages) {
    if (message.type === "tool" && message.tool_call_id) {
      results.set(message.tool_call_id, {
        status: message.status === "error" ? "error" : "success",
        result: message.content,
      });
    }
  }
  const calls: ToolCallView[] = [];
  for (const message of messages) {
    for (const call of message.tool_calls ?? []) {
      if (!call.name) continue;
      const pair = call.id ? results.get(call.id) : undefined;
      calls.push({
        id: call.id ?? `${call.name}`,
        name: call.name,
        args: call.args ?? {},
        status: pair?.status ?? "running",
        result: pair?.result,
      });
    }
  }
  return calls;
}

export function namespaceOf(message: AgentMessage): string | null {
  // astream messages-mode metadata keys the namespace `checkpoint_ns`;
  // checkpoint-copied state uses `langgraph_checkpoint_ns`.
  const ns =
    message.metadata?.langgraph_checkpoint_ns ??
    message.metadata?.checkpoint_ns;
  if (typeof ns !== "string" || ns === "") return null;
  return ns.split(":").slice(0, 2).join(":");
}

/** One assistant turn's process/final-answer split (spec §3).
 *
 * Pure derivation over the current message list — recomputed every render,
 * which is what makes mid-stream demotion (answer text growing tool calls)
 * work without extra state.
 */
export type ProcessItem =
  | { kind: "text"; text: string }
  | { kind: "tool"; call: ToolCallView };

export interface Turn {
  key: string;
  humanText?: string;
  items: ProcessItem[];
  thinkCount: number;
  thinking: boolean;
  answer?: string;
  answerMessageId?: string;
}

function countThinkBlocks(text: string): number {
  return text.split("<think>").length - 1;
}

function hasUnclosedThink(text: string): boolean {
  const open = text.lastIndexOf("<think>");
  return open !== -1 && !text.includes("</think>", open);
}

export function splitTurns(messages: AgentMessage[], answerTextIds: Set<string> = new Set()): Turn[] {
  // Pair tool results globally: id -> status + content.
  const results = new Map<string, { status: "success" | "error"; result: unknown }>();
  for (const message of messages) {
    if (message.type === "tool" && message.tool_call_id) {
      results.set(message.tool_call_id, {
        status: message.status === "error" ? "error" : "success",
        result: message.content,
      });
    }
  }

  const turns: Turn[] = [];
  type Entry = { message: AgentMessage; visible: string; eligible: boolean };
  let entries: Entry[] = [];
  let turn: Turn | null = null;

  const flush = () => {
    if (!turn) return;
    // The answer is the LAST entry with visible text and no tool calls.
    let answer: string | undefined;
    let answerMessageId: string | undefined;
    for (let i = entries.length - 1; i >= 0; i -= 1) {
      if (entries[i].eligible && !answerTextIds.has(entries[i].message.id ?? "")) {
        answer = entries[i].visible;
        answerMessageId = entries[i].message.id;
        entries.splice(i, 1); // answer text is the final output, not a process item
        break;
      }
    }
    for (const entry of entries) {
      // Chronological within a message: text first, then its own tool calls
      // (fixes the observed defect of cards rendering above their text).
      if (entry.visible && !answerTextIds.has(entry.message.id ?? "")) turn.items.push({ kind: "text", text: entry.visible });
      for (const call of entry.message.tool_calls ?? []) {
        if (!call.name) continue;
        const pair = call.id ? results.get(call.id) : undefined;
        turn.items.push({
          kind: "tool",
          call: {
            id: call.id ?? call.name,
            name: call.name,
            args: call.args ?? {},
            status: pair?.status ?? "running",
            result: pair?.result,
          },
        });
      }
    }
    if (answer !== undefined) {
      turn.answer = answer;
      turn.answerMessageId = answerMessageId;
    }
    entries = [];
  };

  messages.forEach((message) => {
    if (message.type === "human") {
      flush();
      turn = {
        key: message.id ?? `turn-${turns.length}`,
        humanText: messageText(message) || undefined,
        items: [],
        thinkCount: 0,
        thinking: false,
      };
      turns.push(turn);
      return;
    }
    if (turn === null) {
      turn = { key: `turn-${turns.length}`, items: [], thinkCount: 0, thinking: false };
      turns.push(turn);
    }
    if (message.type === "tool") return; // results only feed the pairing map
    const text = messageText(message);
    turn.thinkCount += countThinkBlocks(text);
    if (hasUnclosedThink(text)) turn.thinking = true;
    const { visible } = splitThink(text);
    entries.push({
      message,
      visible: visible.trim(),
      eligible: visible.trim() !== "" && (message.tool_calls ?? []).length === 0,
    });
  });
  flush();
  return turns;
}
