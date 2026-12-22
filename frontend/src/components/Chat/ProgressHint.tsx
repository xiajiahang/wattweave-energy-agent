import {useEffect, useState} from 'react';

/** Sample stable work; never queue old steps or delay the answer. */
export function ProgressHint({text, scope}: {text?: string; scope: string}) {
  const [display, setDisplay] = useState({scope, text});
  useEffect(() => {
    if (text?.includes('finished.')) {
      setDisplay({scope, text});
      return;
    }
    const timer = window.setTimeout(() => setDisplay({scope, text}), 700);
    return () => window.clearTimeout(timer);
  }, [text, scope]);
  // Completion, answer text and cancellation remove the hint immediately.
  if (!text) return null;
  const visible = display.scope === scope ? display.text : undefined;
  if (!visible) return null;
  return <div data-testid="thinking-hint" className="thinking-status" role="status" aria-live="polite" aria-atomic="true">
    <span className="status-dot" aria-hidden="true" /><span>{visible}</span>
  </div>;
}
