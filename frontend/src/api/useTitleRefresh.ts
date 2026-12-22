import { useCallback, useEffect, useRef } from 'react';
import { getThreads } from './client';

/** Admission starts a bounded directory refresh, independent of the chat stream. */
export function useTitleRefresh(threadId: string | null, refresh?: () => void) {
  const epoch = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => () => {
    epoch.current += 1;
    clearTimeout(timer.current);
  }, [threadId, refresh]);
  return useCallback(() => {
    if (!threadId || !refresh) return;
    clearTimeout(timer.current);
    const run = ++epoch.current;
    const deadline = Date.now() + 45000;
    const poll = async () => {
      if (epoch.current !== run) return;
      refresh();
      let settled = false;
      try {
        const rows = await getThreads();
        if (epoch.current !== run) return;
        const row = rows.find(item => item.threadId === threadId);
        settled = !row || row.titleStatus === 'done' || row.titleStatus === 'fallback'
          || row.titleSource === 'user' || row.titleSource === 'auto';
      } catch { /* Next bounded refresh can recover a transient directory failure. */ }
      if (!settled && epoch.current === run && Date.now() + 2000 <= deadline) {
        timer.current = setTimeout(() => { void poll(); }, 2000);
      }
    };
    void poll();
  }, [threadId, refresh]);
}
