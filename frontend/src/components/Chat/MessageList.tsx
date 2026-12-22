import { ArrowDown, Check, Copy, ThumbsUp, ThumbsDown, X } from "lucide-react";
// frontend/src/components/Chat/MessageList.tsx
import { useEffect, useMemo, useRef } from "react";
import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  splitTurns,
  messageText,
  splitThink,
  type AgentMessage,
  type Turn,
} from "../../state/agentState";
import { ProgressHint } from "./ProgressHint";
import { PresentationSlot } from './PresentationSlot';
import { copyAnswer, emptyPresentations, liveAnswer, type PresentationState } from '../../state/presentations';
import { ErrorCard } from "./ErrorCard";
import { ProcessBlock } from "./ProcessBlock";
import type { MessageFeedback } from "../../api/client";

function FeedbackControls({
  messageId, feedback, onRate, onRemove,
}: {
  messageId: string;
  feedback?: MessageFeedback;
  onRate: (id: string, rating: "up" | "down", comment?: string) => Promise<void>;
  onRemove: (id: string) => Promise<void>;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  const [reason, setReason] = useState("");
  const [details, setDetails] = useState("");
  const reasons = ["Incorrect or incomplete", "Not what I needed", "Slow or failed response", "Style or tone", "Safety concern", "Other"];
  const comment = [reason, details.trim()].filter(Boolean).join(" — ");
  const act = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try { await action(); return true; } catch { setError("Couldn’t save feedback. Please try again."); }
    finally { setBusy(false); }
  };
  return <div className="feedback-controls">
    <div className="flex gap-2">
      {(["up", "down"] as const).map((rating) => <button
        key={rating} type="button" disabled={busy}
        aria-label={rating === "up" ? "Good response" : "Bad response"}
        aria-pressed={feedback?.rating === rating}
        className="icon-button feedback-button"
        onClick={() => {
          if (feedback?.rating === rating) { void act(() => onRemove(messageId)); return; }
          void act(() => onRate(messageId, rating)).then((saved) => {
            if (!saved) return;
            if (rating === "down") { setReason(""); setDetails(""); dialog.current?.showModal(); }
          });
        }}
      >{rating === "up" ? <ThumbsUp size={18} strokeWidth={1.7} /> : <ThumbsDown size={18} strokeWidth={1.7} />}</button>)}
    </div>
    <dialog ref={dialog} className="feedback-dialog" aria-labelledby={`feedback-title-${messageId}`} onCancel={(event) => { if (busy) event.preventDefault(); }}>
      <form onSubmit={(event) => {
        event.preventDefault();
        void act(() => onRate(messageId, "down", comment || undefined)).then((saved) => {
          if (saved) { dialog.current?.close(); }
        });
      }}>
        <div className="feedback-dialog-header"><h2 id={`feedback-title-${messageId}`}>Share feedback</h2>
          <button type="button" className="icon-button" aria-label="Close feedback" disabled={busy} onClick={() => dialog.current?.close()}><X size={20} /></button></div>
        <p>What could we improve?</p>
        <div className="feedback-reasons">{reasons.map((item) => <button type="button" key={item} disabled={busy} aria-pressed={reason === item} onClick={() => setReason(reason === item ? "" : item)}>{item}</button>)}</div>
        <label htmlFor={`feedback-details-${messageId}`}>Details (optional)</label>
        <textarea id={`feedback-details-${messageId}`} placeholder="Tell us more…" value={details} disabled={busy} maxLength={Math.max(0, 300 - (reason ? reason.length + 3 : 0))} onChange={(event) => setDetails(event.target.value)} />
        <p>Your rating is saved. You can optionally send a reason and details.</p>
        {error ? <p role="alert" className="text-red-600">{error}</p> : null}
        <div className="feedback-dialog-footer"><button type="submit" disabled={busy || !comment || [...comment].length > 300}>{busy ? "Submitting…" : "Submit feedback"}</button></div>
      </form>
    </dialog>
    {error && !dialog.current?.open ? <span role="alert" className="text-red-600">{error}</span> : null}
  </div>;
}

/** Client-side per-turn timing (spec §4.3). A turn first observed already
 * answered (history replay / refresh recovery) never reports a duration. */
interface TurnTiming {
  startAt: number;
  answerAt?: number;
  settledAtFirstSight: boolean;
}

function useTurnDurations(turns: Turn[]): Record<string, number> {
  const timings = useRef(new Map<string, TurnTiming>());
  useEffect(() => {
    const now = Date.now();
    for (const turn of turns) {
      const existing = timings.current.get(turn.key);
      if (!existing) {
        timings.current.set(turn.key, {
          startAt: now,
          answerAt: turn.answer ? now : undefined,
          settledAtFirstSight: Boolean(turn.answer),
        });
      } else if (
        turn.answer &&
        existing.answerAt === undefined &&
        !existing.settledAtFirstSight
      ) {
        existing.answerAt = now;
      }
    }
  }, [turns]);

  const durations: Record<string, number> = {};
  for (const turn of turns) {
    const timing = timings.current.get(turn.key);
    if (timing && !timing.settledAtFirstSight && timing.answerAt !== undefined) {
      durations[turn.key] = (timing.answerAt - timing.startAt) / 1000;
    }
  }
  return durations;
}

export function MessageList({
  messages,
  presentations = emptyPresentations(),
  error,
  lastUserText,
  onRetry,
  loading = false,
  progress,
  showProcess = true,
  feedback = [],
  feedbackEnabled = true,
  onRate,
  onRemove,
}: {
  messages: AgentMessage[];
  presentations?: PresentationState;
  error?: unknown;
  lastUserText?: string;
  onRetry: (text: string) => void;
  loading?: boolean;
  progress?: string;
  showProcess?: boolean;
  feedback?: MessageFeedback[];
  feedbackEnabled?: boolean;
  onRate?: (id: string, rating: "up" | "down", comment?: string) => Promise<void>;
  onRemove?: (id: string) => Promise<void>;
}) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const visibleAnswers = useMemo(() => Object.values(presentations.answers).map(a => liveAnswer(a, messages)),
    [presentations.answers, messages]);
  const answerTextIds = useMemo(() => new Set(visibleAnswers.flatMap(
    a => a.blocks.filter(b => b.kind === 'text').map(b => b.message_id))), [visibleAnswers]);
  const turns = useMemo(() => splitTurns(messages, answerTextIds), [messages, answerTextIds]);
  const durations = useTurnDurations(turns);
  const lastTurn = turns[turns.length - 1];
  const thinking = lastTurn?.thinking ?? false;
  const hasCurrentAnswerText = Boolean(lastTurn?.answer) || visibleAnswers.some(a =>
    a.human_message_id === lastTurn?.key && a.blocks.some(b => b.kind === 'text' &&
      messages.some(m => m.id === b.message_id && splitThink(messageText(m)).visible.trim())));

  const following = useRef(true);
  const [away, setAway] = useState(false);
  useEffect(() => {
    const el = scrollerRef.current;
    if (el && following.current) el.scrollTop = el.scrollHeight;
  }, [messages, presentations, error, loading]);
  const toBottom = () => {
    const el = scrollerRef.current;
    if (el) el.scrollTop = el.scrollHeight;
    following.current = true;
    setAway(false);
  };

  return (
    <div
      ref={scrollerRef}
      className="message-scroll"
      onScroll={() => {
        const el = scrollerRef.current;
        if (!el) return;
        following.current = el.scrollHeight - el.scrollTop - el.clientHeight < 72;
        setAway(!following.current);
      }}
    >
      <div className="transcript">
      {turns.length === 0 && !loading && !error ? <div className="chat-welcome">
        <h1>How can I help<br />with your home energy?</h1>
        <p className="welcome-caption">Let’s talk solar, batteries and energy use.</p>
      </div> : null}
      {turns.map((turn) => {
        const answer = visibleAnswers.find(a => a.human_message_id === turn.key);
        const blocks = answer ? [...answer.blocks].sort((a,b) => a.order-b.order) : [];
        const hasReady = blocks.some(b => b.kind === 'component' && presentations.components[b.block_id]?.status === 'READY');
        const hasText = blocks.some(b => b.kind === 'text' && messages.some(m => m.id === b.message_id && splitThink(messageText(m)).visible));
        const responseText = answer ? copyAnswer(answer, presentations, messages) : turn.answer;
        const feedbackId = answer?.answer_id ?? turn.answerMessageId;
        return (
        <div key={turn.key} className="chat-turn">
          {turn.humanText ? (
            <div
              data-testid="message-user"
              className="user-message"
            >
              {turn.humanText}
            </div>
          ) : null}
          {showProcess && turn.items.length > 0 ? (
            <ProcessBlock turn={turn} durationSeconds={durations[turn.key]} />
          ) : null}
          {(answer || turn.answer) ? (
            <div
              data-testid="message-assistant"
              className="assistant-message"
            >
              {answer ? blocks.map(block => {
                if (block.kind === 'component') {
                  const event = presentations.components[block.block_id];
                  return event || answer.status === 'GENERATING' ? <PresentationSlot key={block.block_id} event={event} component={block.component} /> : null;
                }
                const message = messages.find(m => m.id === block.message_id);
                const text = message ? splitThink(messageText(message)).visible : '';
                return text ? <ReactMarkdown key={block.block_id} remarkPlugins={[remarkGfm]} components={{ table: ({ children }) => <div className="my-3 max-w-full overflow-x-auto"><table className="answer-table">{children}</table></div>, th: ({ children, style }) => <th style={style}>{children}</th>, td: ({ children, style }) => <td style={style}>{children}</td> }}>{text}</ReactMarkdown> : null;
              }) : <ReactMarkdown
                remarkPlugins={[remarkGfm]}
                components={{
                  p: ({ children }) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
                  h1: ({ children }) => <h1 className="my-3 text-lg font-semibold">{children}</h1>,
                  h2: ({ children }) => <h2 className="my-3 text-base font-semibold">{children}</h2>,
                  h3: ({ children }) => <h3 className="my-2 font-semibold">{children}</h3>,
                  ul: ({ children }) => <ul className="my-2 list-disc space-y-1 pl-5">{children}</ul>,
                  ol: ({ children }) => <ol className="my-2 list-decimal space-y-1 pl-5">{children}</ol>,
                  blockquote: ({ children }) => <blockquote className="my-2 border-l-2 border-gray-400 pl-3 text-gray-700">{children}</blockquote>,
                  a: ({ href, children }) => <a href={href} className="text-[#0874d9] underline" target="_blank" rel="noopener noreferrer">{children}</a>,
                  code: ({ children }) => <code className="rounded bg-gray-200 px-1 font-mono text-xs">{children}</code>,
                  pre: ({ children }) => <pre className="my-2 overflow-x-auto rounded bg-gray-900 p-3 text-gray-100 [&_code]:bg-transparent [&_code]:p-0 [&_code]:text-inherit">{children}</pre>,
                  table: ({ children }) => <div className="my-3 max-w-full overflow-x-auto"><table className="answer-table min-w-full border-collapse text-left text-sm">{children}</table></div>,
                  th: ({ children, style }) => <th style={style} className="border-b border-gray-300 bg-gray-50 px-3 py-2 font-semibold">{children}</th>,
                  td: ({ children, style }) => <td style={style} className="border-b border-gray-300 px-3 py-2 align-top">{children}</td>,
                }}
              >{turn.answer}</ReactMarkdown>}
              {answer && answer.status !== 'GENERATING' && !hasReady && !hasText ? <p role="status">此内容暂时无法展示 / This content could not be displayed.</p> : null}
              <div className="response-actions" role="group" aria-label="Response actions">
              {responseText && !(loading && turn === lastTurn) ? <CopyAnswer text={responseText} /> : null}
              {feedbackEnabled && (!answer || answer.status === 'COMPLETE') && feedbackId && onRate && onRemove ?
                <FeedbackControls messageId={feedbackId}
                  feedback={feedback.find((item) => item.assistant_message_id === feedbackId)}
                  onRate={onRate} onRemove={onRemove} /> : null}
              </div>
            </div>
          ) : null}
        </div>
      ); })}
      <ProgressHint scope={lastTurn?.key ?? 'current'} text={
        loading && progress && (!progress.includes('Preparing your answer') || !hasCurrentAnswerText) ? progress :
        ((thinking || (loading && !lastTurn?.answer)) && !Object.values(presentations.answers).some(a => a.human_message_id === lastTurn?.key && a.blocks.length > 0)) ? 'Thinking…' : undefined
      } />
      {away && <button className="scroll-bottom icon-button" aria-label="Scroll to bottom" onClick={toBottom}><ArrowDown size={19} /></button>}
      {error ? (
        <ErrorCard message={String(error)} onRetry={() => onRetry(lastUserText ?? "")} />
      ) : null}
      </div>
    </div>
  );
}

function CopyAnswer({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => () => clearTimeout(timer.current), []);
  return <div className="copy-action"><button className="icon-button" aria-label={copied ? "Copied" : "Copy response"}
    onClick={async () => {
      try {
        await navigator.clipboard.writeText(text);
        setCopied(true); setFailed(false);
        clearTimeout(timer.current);
        timer.current = setTimeout(() => setCopied(false), 1800);
      } catch { setFailed(true); }
    }}>{copied ? <Check size={17} /> : <Copy size={17} />}</button>
    {failed && <span role="status">Couldn’t copy. Touch and hold to select the text.</span>}
  </div>;
}
