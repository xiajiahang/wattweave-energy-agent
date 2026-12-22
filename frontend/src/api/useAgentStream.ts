// frontend/src/api/useAgentStream.ts
/** The single SDK dependency point (spec §5.2).
 *
 * Wraps useStream so components never import the SDK directly; if the
 * package API drifts (R1), only this file changes.
 */
import { useEffect, useRef, useState } from "react";
import { runStreamFetch } from "./runStreamFetch";
import { useStream } from "@langchain/langgraph-sdk/react";
import { absoluteApiUrl, authHeaders, cancelRun, getPresentations, getThreadState } from "./client";
import { normalizeMessages, messageText, splitThink, type Todo } from "../state/agentState";

import { updateProgress, progressText, type ToolProgressState } from "../state/toolProgress";
import type { PresentationAnswer } from '../state/presentationTypes';
import { applyPresentation, emptyPresentations, restoreManifests, type PresentationState } from '../state/presentations';

export interface AgentStateShape extends Record<string, unknown> {
  messages: unknown[];
  todos?: Todo[];
  answer_manifest?: PresentationAnswer[];
}

export interface AgentStreamApi {
  messages: unknown[];
  presentations: PresentationState;
  todos: Todo[];
  loading: boolean;
  progress?: string;
  error: unknown;
  submit: (text: string) => void;
  retry: (text: string) => void;
  stop: () => void;
}

export function useAgentStream(
  threadId: string | null,
  onError: (error: unknown) => void,
  onAdmitted?: () => void,
): AgentStreamApi {
  const activeThread = useRef(threadId);
  activeThread.current = threadId;
  const [visuals, setVisuals] = useState({ threadId, data: emptyPresentations() });
  const update = (raw: unknown) => {
    if (activeThread.current !== threadId) return;
    setVisuals(previous => ({ threadId, data: applyPresentation(
      previous.threadId === threadId ? previous.data : emptyPresentations(), raw) }));
  };
  const acceptingTasks = useRef(true);
  const stopped = useRef(false);
  const reportedError = useRef(false);
  const hasAnswer = useRef(false);
  const componentIdsAtStart = useRef(new Set<string>());
  const [tasks, setTasks] = useState<ToolProgressState>({active:{}});
  const lastRunId = useRef<string | null>(null);
  const lastRequestId = useRef<string | null>(null);
  const stream = useStream<AgentStateShape>({
    apiUrl: absoluteApiUrl(),
    assistantId: "wattweave_home_energy_agent",
    threadId: threadId ?? undefined,
    messagesKey: "messages",
    defaultHeaders: authHeaders(),
    callerOptions: { maxRetries: 0, fetch: runStreamFetch },
    onError: error => {
      if (activeThread.current !== threadId || stopped.current || reportedError.current) return;
      reportedError.current = true;
      const raw = String(error);
      // Admission errors belong to the existing usage/access UI.
      if (/"code"\s*:\s*"(MONTHLY_LIMITED|COST_LIMITED|COST_UNVERIFIED|RATE_LIMITED|IN_PROGRESS)"/.test(raw)) onError(error);
      else if (raw.includes("本次处理遇到问题，")) onError(new Error(
        raw.includes("回答尚未完成")
          ? "本次处理遇到问题，回答尚未完成，请稍后重试。"
          : "本次处理遇到问题，暂时无法完成，请稍后重试。"));
      else onError(new Error(hasAnswer.current
        ? "本次处理遇到问题，回答尚未完成，请稍后重试。"
        : "本次处理遇到问题，暂时无法完成，请稍后重试。"));
      acceptingTasks.current = false;
      setTasks({active:{}});
    },
    onCustomEvent: update,
    onTaskEvent: data => {
      if (activeThread.current === threadId && acceptingTasks.current) setTasks(previous => updateProgress(previous, data));
    },
    onMetadataEvent: data => {
      if (activeThread.current === threadId && 'run_id' in data) {
        lastRunId.current = String(data.run_id);
        onAdmitted?.();
      }
    },
    onStop: ({mutate}) => {
      if (!threadId) return;
      void (async () => {
        try {
          if (lastRunId.current) await cancelRun(threadId, lastRunId.current);
          // Cancellation acknowledgement precedes durable finalization. Poll
          // briefly for its state, without inferring completion from disconnect.
          for (let attempt = 0; attempt < 20; attempt += 1) {
            const snapshot = await getThreadState(threadId);
            if (activeThread.current !== threadId) return;
            const answers = (snapshot.values.answer_manifest ?? []) as PresentationAnswer[];
            if (answers.some(a => a.status === 'GENERATING') && attempt < 19) {
              await new Promise(resolve => setTimeout(resolve,50));
              continue;
            }
            mutate(snapshot.values as Partial<AgentStateShape>);
            for (const answer of answers) {
              update({type:'answer_manifest',event_version:1,answer});
              for (const event of await getPresentations(threadId,answer.answer_id)) update(event);
            }
            return;
          }
        } catch { /* Reload resumes from the saved server state if unavailable. */ }
      })();
    },
  });
  useEffect(() => {
    acceptingTasks.current = true;
    setVisuals({ threadId, data: emptyPresentations() });
    setTasks({active:{}});
    lastRunId.current = null;
    lastRequestId.current = null;
  }, [threadId]);
  const manifests = stream.values?.answer_manifest ?? [];
  const manifestKey = manifests.map(a => `${a.answer_id}:${a.revision}`).join(',');
  useEffect(() => {
    if (!threadId) return;
    let current = true;
    setVisuals(previous => ({ threadId, data: restoreManifests(
      previous.threadId === threadId ? previous.data : emptyPresentations(), manifests) }));
    // Same reducer and stable IDs for initial hydration, reconnect and completion.
    for (const answer of manifests) {
      const known = visuals.threadId === threadId ? visuals.data.components : {};
      if (answer.status !== 'GENERATING' && answer.blocks.filter(b => b.kind === 'component')
          .every(b => known[b.block_id] && known[b.block_id].status !== 'PENDING')) continue;
      void getPresentations(threadId, answer.answer_id).then(events => {
        if (!current || activeThread.current !== threadId) return;
        for (const event of events) update(event);
      }).catch(() => { /* Text remains usable; subsequent state refresh retries recovery. */ });
    }
    return () => { current = false; };
    // The primitive key avoids refetching on token-only changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [threadId, manifestKey, stream.isLoading]);
  useEffect(() => { if (!stream.isLoading) setTasks({active:{}}); }, [stream.isLoading]);
  const currentMessages = normalizeMessages(stream.messages);
  const userIndex = currentMessages.map(message => message.type).lastIndexOf("human");
  if (!stopped.current) hasAnswer.current = currentMessages.slice(userIndex + 1).some(
    message => message.type === "ai" && Boolean(splitThink(messageText(message)).visible)
  ) || Object.values(visuals.data.components).some(component => component.status === "READY"
    && !componentIdsAtStart.current.has(component.block_id));
  const send = (text: string, requestId: string) => {
    stopped.current = false;
    reportedError.current = false;
    hasAnswer.current = false;
    componentIdsAtStart.current = new Set(Object.keys(visuals.data.components));
    acceptingTasks.current = true;
    setTasks({active:{}});
    lastRunId.current = null;
    void stream.submit(
      { messages: [{ type: "human", content: text }] },
      { streamMode: ["messages", "values", "custom", "tasks"], config: { configurable: { request_id: requestId } } }
    );
  };
  return {
    messages: normalizeMessages(stream.messages),
    presentations: visuals.threadId === threadId ? visuals.data : emptyPresentations(),
    todos: (stream.values?.todos ?? []) as Todo[],
    loading: stream.isLoading,
    progress: stream.isLoading ? progressText(tasks) : undefined,
    error: stream.error,
    submit: (text: string) => {
      const requestId = crypto.randomUUID();
      lastRequestId.current = requestId;
      send(text, requestId);
    },
    retry: (text: string) => send(text, lastRequestId.current ?? crypto.randomUUID()),
    stop: () => {
      stopped.current = true;
      acceptingTasks.current = false;
      setTasks({active:{}});
      void stream.stop();
    },
  };
}
