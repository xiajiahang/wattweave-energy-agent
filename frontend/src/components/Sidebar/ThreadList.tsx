import { MessageSquare, Plus, ChevronRight } from "lucide-react";
import type { ThreadSummary } from "../../api/client";

export function ThreadList({ threads, plantId, activeThreadId, onNew, onSelect }: {
  threads: ThreadSummary[]; plantId: string | null; activeThreadId: string | null;
  onNew: () => void; onSelect: (threadId: string) => void;
}) {
  const inPlant = threads.filter((thread) => thread.plantId === plantId);
  return <div className="thread-list">
    <button data-testid="new-conversation" className="new-chat-button" onClick={onNew}><Plus size={19} />New chat</button>
    <p className="history-label">Recent chats</p>
    {inPlant.length === 0 && <p className="history-empty">Your conversations will appear here.</p>}
    {inPlant.map((thread) => <button key={thread.threadId} data-testid="thread-item"
      className="thread-row" title={thread.title || "New chat"}
      aria-current={thread.threadId === activeThreadId ? "page" : undefined}
      onClick={() => onSelect(thread.threadId)}>
      <MessageSquare size={18} /><span>{thread.title || "New chat"}</span><ChevronRight size={16} />
    </button>)}
  </div>;
}
