import { developerDiagnostics } from "../config/developer";
import { useState } from "react";
import { ChevronLeft, History, SquarePen } from "lucide-react";
import { ChatPane } from "./ChatPane";
import { ConnectionBanner } from "./ConnectionBanner";
import { useSession } from "../state/session";
import { PlantSwitcher } from "./Sidebar/PlantSwitcher";
import { ThreadList } from "./Sidebar/ThreadList";

export function AppShell() {
  const session = useSession();
  const [history, setHistory] = useState(false);
  const plant = session.plants.find((item) => item.plantId === session.activePlantId);
  return <div className="app-shell">
    <ConnectionBanner message={session.serviceError} />
    <header className="app-header">
      <button className="icon-button" aria-label={history ? "Back to chat" : "Back"} onClick={() => {
        if (history) setHistory(false);
        else window.history.back();
      }}><ChevronLeft size={23} /></button>
      <div className="header-title"><span>{history ? "Chat history" : "WattWeave"}</span>
        <span className="header-context">{plant?.name ?? "Home energy"}</span></div>
      <button className="icon-button" aria-label={history ? "New chat" : "Chat history"} onClick={() => {
        if (history) { void session.newConversation(); setHistory(false); }
        else setHistory(true);
      }}>{history ? <SquarePen size={21} /> : <History size={21} />}</button>
    </header>
    {history ? <main className="history-page">
      {developerDiagnostics ? <PlantSwitcher plants={session.plants} activePlantId={session.activePlantId} onSelect={session.setActivePlantId} /> : null}
      <ThreadList threads={session.threads} plantId={session.activePlantId} activeThreadId={session.activeThreadId}
        onNew={() => { void session.newConversation(); setHistory(false); }}
        onSelect={(id) => { session.selectThread(id); setHistory(false); }} />
    </main> : <main className="chat-main">
      {session.activeThreadId ? <ChatPane key={session.activeThreadId} threadId={session.activeThreadId} onRunComplete={session.refreshThreads} />
        : <div className="session-loading" role="status">Connecting to your home…</div>}
    </main>}
  </div>;
}
