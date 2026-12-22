/** Dev-only protocol probe (spec R1/R2). Open with ?probe=1.
 *
 * Verifies: (1) the installed SDK's useStream accepts our props and
 * streams against the FastAPI protocol subset; (2) what metadata the
 * backend attaches to messages (subagent namespaces for R2).
 * Expected: text streams into <pre id="messages">, values JSON shows
 * todos, no console errors.
 */
import { useState } from "react";
import { useStream } from "@langchain/langgraph-sdk/react";
import { absoluteApiUrl, authHeaders, createThread } from "../api/client";

interface ProbeState extends Record<string, unknown> {
  messages: unknown[];
  todos?: unknown[];
}

export default function ProbePage({ apiUrl }: { apiUrl?: string }) {
  const [threadId, setThreadId] = useState<string | null>(null);
  const stream = useStream<ProbeState>({
    apiUrl: apiUrl ?? absoluteApiUrl(),
    assistantId: "wattweave_home_energy_agent",
    threadId: threadId ?? undefined,
    onThreadId: setThreadId,
    messagesKey: "messages",
    defaultHeaders: authHeaders(),
    onError: (error: unknown) => console.error("probe stream error", error),
  });

  return (
    <div className="p-4 space-y-2 font-mono text-sm">
      <button
        data-testid="probe-create"
        onClick={async () => {
          const { thread_id } = await createThread("plant_demo");
          setThreadId(thread_id);
        }}
        className="border px-2 py-1"
      >
        create thread
      </button>
      <button
        data-testid="probe-send"
        disabled={!threadId || stream.isLoading}
        onClick={() =>
          stream.submit(
            { messages: [{ type: "human", content: "你好" }] },
            { streamMode: ["messages", "values"] }
          )
        }
        className="border px-2 py-1"
      >
        submit
      </button>
      <div>
        loading: {String(stream.isLoading)} thread: {threadId}
      </div>
      <pre data-testid="probe-messages">
        {JSON.stringify(stream.messages, null, 2)}
      </pre>
      <pre data-testid="probe-values">
        {JSON.stringify(stream.values, null, 2)}
      </pre>
    </div>
  );
}
