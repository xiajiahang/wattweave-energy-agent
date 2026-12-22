import { useEffect } from "react";
import { AssistantRuntimeProvider, ComposerPrimitive, useExternalStoreRuntime, useAuiState, useAui, type ThreadMessage } from "@assistant-ui/react";
import { ArrowUp, Square } from "lucide-react";

interface Props {
  disabled?: boolean;
  /** Optional controlled draft for local presentation/asset previews. */
  draftText?: string;
  loading: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
}

function Input({ disabled, loading, draftText }: Pick<Props, "disabled" | "loading" | "draftText">) {
  const aui = useAui();
  useEffect(() => { if (draftText !== undefined) aui.composer.setText(draftText); }, [aui, draftText]);
  const text = useAuiState((s) => s.composer.text);
  const length = Array.from(text).length;
  return <div className="composer-dock">
    <ComposerPrimitive.Root className="chat-composer">
      <ComposerPrimitive.Input
        data-testid="composer-input" aria-label="Message Energy Assistant"
        className="composer-input" placeholder="Ask about your home energy"
        minRows={1} maxRows={6} disabled={disabled}
        unstable_insertNewlineOnTouchEnter addAttachmentOnPaste={false}
        unstable_focusOnRunStart={false} unstable_focusOnScrollToBottom={false}
        unstable_focusOnThreadSwitched={false}
        onKeyDown={(event) => {
          if (event.nativeEvent.isComposing || disabled || loading || length > 2000) {
            if (event.key === "Enter" && !event.shiftKey) event.preventDefault();
          }
        }}
      />
      {loading ? <ComposerPrimitive.Cancel data-testid="composer-stop" aria-label="Stop generating" className="send-button"><Square size={16} fill="currentColor" /></ComposerPrimitive.Cancel>
        : <ComposerPrimitive.Send data-testid="composer-send" aria-label="Send" className="send-button" disabled={disabled || !text.trim() || length > 2000}><ArrowUp size={20} strokeWidth={2.4} /></ComposerPrimitive.Send>}
    </ComposerPrimitive.Root>
    {length > 1800 && <p className="input-limit" role="status">{length}/2000{length > 2000 ? " · Please shorten your message" : ""}</p>}
  </div>;
}

/** The stream remains authoritative. The external-store runtime supplies
 * composition, autosizing and send/cancel primitives without another transport. */
export function Composer(props: Props) {
  const runtime = useExternalStoreRuntime<ThreadMessage>({
    messages: [], isRunning: props.loading,
    onNew: async (message) => {
      const text = message.content.filter((part) => part.type === "text")
        .map((part) => part.type === "text" ? part.text : "").join("\n").trim();
      if (!props.disabled && !props.loading && text && Array.from(text).length <= 2000) props.onSend(text);
    },
    onCancel: async () => props.onStop(),
  });
  return <AssistantRuntimeProvider runtime={runtime}><Input {...props} /></AssistantRuntimeProvider>;
}
