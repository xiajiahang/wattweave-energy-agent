// frontend/src/state/session.ts
import { useCallback, useEffect, useState } from "react";
import { createThread, getPlants, getThreads, type Plant, type ThreadSummary } from "../api/client";

export interface SessionApi {
  plants: Plant[];
  threads: ThreadSummary[];
  activePlantId: string | null;
  setActivePlantId: (plantId: string) => void;
  activeThreadId: string | null;
  selectThread: (threadId: string) => void;
  newConversation: () => Promise<void>;
  refreshThreads: () => void;
  serviceError: string | null;
}

export function useSession(): SessionApi {
  const [plants, setPlants] = useState<Plant[]>([]);
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [activePlantId, setActivePlantIdState] = useState<string | null>(null);
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [serviceError, setServiceError] = useState<string | null>(null);

  useEffect(() => {
    getPlants()
      .then((loaded) => {
        setPlants(loaded);
        setActivePlantIdState(loaded[0]?.plantId ?? null);
      })
      .catch((error) => setServiceError(String(error)));
  }, []);

  const refreshThreads = useCallback(() => {
    getThreads().then(setThreads).catch(() => undefined);
  }, []);

  const newConversation = useCallback(async () => {
    if (!activePlantId) return;
    try {
      const created = await createThread(activePlantId);
      setActiveThreadId(created.thread_id);
      refreshThreads();
    } catch (error) {
      setServiceError(String(error));
    }
  }, [activePlantId, refreshThreads]);

  // 挂载/切 Plant：先恢复该 Plant 最近会话（spec §6 刷新回放恢复），无则新建
  useEffect(() => {
    if (!activePlantId) return;
    let cancelled = false;
    (async () => {
      try {
        const existing = await getThreads();
        if (cancelled) return;
        const mine = existing.filter((thread) => thread.plantId === activePlantId);
        if (mine.length > 0) {
          setActiveThreadId(mine[0].threadId);
          refreshThreads();
        } else {
          await newConversation();
        }
      } catch (error) {
        setServiceError(String(error));
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activePlantId]);

  const setActivePlantId = useCallback((plantId: string) => {
    setActiveThreadId(null); // 切 Plant 即失效旧线程（不变式 3）
    setActivePlantIdState(plantId);
  }, []);

  const selectThread = useCallback((threadId: string) => {
    if (threads.some((thread) => thread.threadId === threadId && thread.plantId === activePlantId)) {
      setActiveThreadId(threadId);
    }
  }, [threads, activePlantId]);

  return {
    plants,
    threads,
    activePlantId,
    setActivePlantId,
    activeThreadId,
    selectThread,
    newConversation,
    refreshThreads,
    serviceError,
  };
}
