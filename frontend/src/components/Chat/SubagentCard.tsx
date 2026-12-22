// frontend/src/components/Chat/SubagentCard.tsx
import { useState } from "react";
import { messageText, type AgentMessage } from "../../state/agentState";

/** Renders one subagent namespace's nested stream (spec §4.4).
 *
 * Live grouping depends on stream metadata reaching the client (R2);
 * if the probe found no namespaces, ChatPane simply never renders this
 * card and the task tool still shows via ToolCallCard — the documented
 * fallback.
 */
export function SubagentCard({
  namespace,
  messages,
}: {
  namespace: string;
  messages: AgentMessage[];
}) {
  const [open, setOpen] = useState(false);
  return (
    <div data-testid="subagent-card" className="max-w-xl rounded border px-3 py-2 text-sm">
      <button
        data-testid="subagent-toggle"
        className="flex w-full items-center justify-between"
        onClick={() => setOpen((value) => !value)}
      >
        <span>🧩 子任务 {namespace}</span>
        <span className="text-gray-500">{open ? "收起" : `展开 (${messages.length})`}</span>
      </button>
      {open && (
        <div className="mt-2 space-y-1 border-l pl-3">
          {messages.map((message, index) => (
            <div key={message.id ?? index} data-testid="subagent-message" className="text-gray-700">
              {messageText(message)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
