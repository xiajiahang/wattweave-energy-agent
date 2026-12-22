// frontend/src/components/ChatPane.tsx
import { useEffect, useRef, useState } from "react";
import { useTitleRefresh } from "../api/useTitleRefresh";
import { useAgentStream } from "../api/useAgentStream";
import { deleteFeedback, getAgentUsage, getFeedback, putFeedback, getModelObservations,
  type AgentUsage, type MessageFeedback, type ObservationPage } from "../api/client";
import {
  type AgentMessage,
} from "../state/agentState";
import { developerDiagnostics } from "../config/developer";
import { ModelObservations } from "./Chat/ModelObservations";
import { Composer } from "./Chat/Composer";
import { MessageList } from "./Chat/MessageList";


export function ChatPane({ threadId, onRunComplete }: {
  threadId: string | null; onRunComplete?: () => void;
}) {
  const [observations, setObservations] = useState<ObservationPage | null>(null);
  const [lastUserText, setLastUserText] = useState("");
  const [streamError, setStreamError] = useState<unknown>(null);
  const [usage, setUsage] = useState<AgentUsage | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const [feedback, setFeedback] = useState<MessageFeedback[]>([]);
  const wasLoading = useRef(false);
  const activeThread = useRef(threadId);
  activeThread.current = threadId;
  const refreshTitle = useTitleRefresh(threadId, onRunComplete);
  const stream = useAgentStream(threadId, setStreamError, refreshTitle);
  useEffect(() => {
    setStreamError(null);
  }, [threadId]);
  useEffect(() => {
    setFeedback([]);
    if (!threadId || stream.loading) return;
    let active = true;
    void getFeedback(threadId).then((next) => { if (active) setFeedback(next); })
      .catch(() => { if (active) setFeedback([]); });
    return () => { active = false; };
  }, [threadId, stream.loading]);
  useEffect(() => {
    if (wasLoading.current && !stream.loading) {
      onRunComplete?.();
      wasLoading.current = false;
    }
    wasLoading.current = stream.loading;
  }, [stream.loading, onRunComplete]);
  const rate = async (id: string, rating: "up" | "down", comment?: string) => {
    if (!threadId) return;
    await putFeedback(threadId, id, rating, comment);
    const next = await getFeedback(threadId);
    if (activeThread.current === threadId) setFeedback(next);
  };
  const remove = async (id: string) => {
    if (!threadId) return;
    await deleteFeedback(threadId, id);
    const next = await getFeedback(threadId);
    if (activeThread.current === threadId) setFeedback(next);
  };
  useEffect(() => {
    if (!threadId || stream.loading) return;
    let active = true;
    void getAgentUsage(threadId).then((next) => {
      if (active) {
        setUsage(next);
        setDismissed(sessionStorage.getItem(`wattweave:usage-warning:${next.plantId}:${next.period}`) === "1");
      }
    }).catch(() => { if (active) setUsage(null); });
    return () => { active = false; };
  }, [threadId, stream.loading]);
  useEffect(() => {
    setObservations(null);
    if (!developerDiagnostics || !threadId || stream.loading) return;
    let active = true;
    const refresh = () => {
      void getModelObservations(threadId).then(data => { if (active) setObservations(data); })
        .catch(() => { if (active) setObservations(null); });
    };
    refresh();
    const timer = window.setTimeout(refresh, 31500);
    return () => { active = false; window.clearTimeout(timer); };
  }, [threadId, stream.loading]);
  const moreObservations = () => {
    if (!threadId || observations?.next_offset == null) return;
    void getModelObservations(threadId, observations.next_offset).then(page => {
      if (activeThread.current === threadId) setObservations(previous => previous ? {
        ...page, turns: [...previous.turns, ...page.turns],
      } : page);
    }).catch(() => { /* Keep the existing page available for retry. */ });
  };
  const messages = stream.messages as AgentMessage[];

  return (
    <div className="chat-pane">
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {usage?.nearLimit && !dismissed ? (
          <div className="mx-4 mt-3 rounded bg-amber-50 p-2 text-sm text-amber-900">
            You’re approaching this month’s assistant usage limit. Access resets on {usage.resetsAt.slice(0, 16).replace("T", " ")} ({usage.timezone}).
            <button className="ml-2 underline" onClick={() => {
              sessionStorage.setItem(`wattweave:usage-warning:${usage.plantId}:${usage.period}`, "1");
              setDismissed(true);
            }}>Got it</button>
          </div>
        ) : null}
        <MessageList
          messages={messages}
          presentations={stream.presentations}
          loading={stream.loading}
          progress={stream.progress}
          showProcess={developerDiagnostics}
          error={streamError}
          lastUserText={lastUserText}
          onRetry={(text) => {
            setStreamError(null);
            stream.retry(text);
          }}
          feedback={feedback}
          feedbackEnabled={!stream.loading}
          onRate={rate}
          onRemove={remove}
        />
        {developerDiagnostics ? <ModelObservations data={observations} onMore={moreObservations} /> : null}
        <Composer
          disabled={!threadId}
          loading={stream.loading}
          onSend={(text) => {
            setStreamError(null);
            setLastUserText(text);
            stream.submit(text);
          }}
          onStop={() => stream.stop()}
        />
      </div>

    </div>
  );
}
