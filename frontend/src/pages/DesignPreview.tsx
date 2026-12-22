import { useState } from "react";
import { ChevronLeft, History, SquarePen } from "lucide-react";
import { Composer } from "../components/Chat/Composer";
import { MessageList } from "../components/Chat/MessageList";
import { ThreadList } from "../components/Sidebar/ThreadList";
import type { MessageFeedback } from "../api/client";
import type { AgentMessage } from "../state/agentState";

const question: AgentMessage = { id: "preview-user", type: "human", content: "How is my home’s energy use today?" };
const answer: AgentMessage = { id: "preview-answer", type: "ai", content: "Your home’s energy use looks steady today. **Solar and your battery supplied most of your electricity.**\n\nAs of 4:30 pm today:\n\n| Energy | Total |\n| --- | --- |\n| Home consumption | 12.3 kWh |\n| Solar generation | 15.8 kWh |\n| Grid import | 2.1 kWh |\n\nSolar generation will fall this evening, so keep an eye on your battery’s remaining charge.\n\nThese figures cover today so far, rather than the full day." };
const toolStart: AgentMessage = { id: "preview-tools", type: "ai", content: "", tool_calls: [
  { id: "preview-done", name: "get_plant_statistics", args: { period: "today" } },
  { id: "preview-running", name: "get_plant_current_state", args: {} },
] };
const toolResult: AgentMessage = { type: "tool", tool_call_id: "preview-done", content: '{"home_consumption_kwh":12.3,"solar_generation_kwh":15.8}', status: "success" };
type State = "empty" | "running" | "answer" | "history";
export default function DesignPreview() {
  const [state, setState] = useState<State>("empty");
  const [feedback, setFeedback] = useState<MessageFeedback[]>([]);
  const [messages, setMessages] = useState<AgentMessage[]>([]);
  const select = (next: State) => {
    setState(next); setMessages(next === "running" ? [question, toolStart, toolResult] : next === "answer" ? [question, answer] : []);
  };
  return <div className="preview-stage">
    <div className="preview-toolbar"><span>Mobile preview · Sample data</span>
      <div>{([["empty", "New chat"], ["running", "Generating"], ["answer", "Response"], ["history", "History"]] as const).map(([key, label]) =>
        <button key={key} aria-pressed={state === key} onClick={() => select(key)}>{label}</button>)}</div>
    </div>
    <div className="preview-device app-shell">
      <header className="app-header"><button className="icon-button" aria-label="Back to chat" onClick={() => select("empty")}><ChevronLeft size={23} /></button>
        <div className="header-title"><span>{state === "history" ? "Chat history" : "Energy Assistant"}</span><span className="header-context">My Home</span></div>
        <button className="icon-button" aria-label={state === "history" ? "New chat" : "Chat history"} onClick={() => select(state === "history" ? "empty" : "history")}>{state === "history" ? <SquarePen size={21} /> : <History size={21} />}</button>
      </header>
      {state === "history" ? <main className="history-page"><ThreadList plantId="demo" activeThreadId="one" threads={[
        { threadId: "one", plantId: "demo", title: "Today’s home energy use", createdAt: "2026-10-03" },
        { threadId: "two", plantId: "demo", title: "Why isn’t my battery fully charged?", createdAt: "2026-10-02" },
        { threadId: "three", plantId: "demo", title: "Understanding solar self-consumption", createdAt: "2026-10-01" },
      ]} onNew={() => select("empty")} onSelect={() => select("answer")} /></main>
        : <main className="chat-main"><div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <MessageList messages={messages} loading={state === "running"} onRetry={() => select("running")}
            feedback={feedback} feedbackEnabled={state !== "running"}
            onRate={async (id, rating, comment) => setFeedback([{ assistant_message_id: id, rating, comment: comment ?? null, updated_at: new Date().toISOString() }])}
            onRemove={async () => setFeedback([])} />
          <Composer loading={state === "running"} onStop={() => { setState("answer"); }} onSend={(text) => {
            setMessages([...messages, { type: "human", content: text }]); setState("running");
          }} />
        </div></main>}
    </div>
  </div>;
}
