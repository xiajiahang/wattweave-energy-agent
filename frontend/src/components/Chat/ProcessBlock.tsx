// frontend/src/components/Chat/ProcessBlock.tsx
import { Activity, ChevronDown } from "lucide-react";
import { useState } from "react";
import type { Turn } from "../../state/agentState";
import { ToolCallCard } from "./ToolCallCard";

/** One assistant turn's execution process (spec §4.1).
 *
 * Auto rule: expanded while the turn has no answer, collapsed to the summary
 * chip once the answer starts streaming. A click writes an explicit override
 * that wins over the auto rule for the rest of the turn. The collapsed state
 * mounts only the chip — items stay unmounted. */
export function ProcessBlock({
  turn,
  durationSeconds,
}: {
  turn: Turn;
  durationSeconds?: number;
}) {
  const [override, setOverride] = useState<boolean | null>(null);
  const expanded = override ?? !turn.answer;

  const toolCount = turn.items.filter((item) => item.kind === "tool").length;
  const seconds =
    durationSeconds !== undefined && Math.round(durationSeconds) >= 1
      ? Math.round(durationSeconds)
      : undefined;
  const segments = [
    ...(turn.thinkCount > 0 ? [`${turn.thinkCount} steps`] : []),
    ...(toolCount > 0 ? [`${toolCount} tool call${toolCount === 1 ? "" : "s"}`] : []),
    ...(seconds !== undefined ? [`${seconds}s`] : []),
  ];

  return (
    <div className="execution-trace">
      <button
        type="button"
        data-testid="process-chip"
        aria-expanded={expanded}
        onClick={() => setOverride(!expanded)}
        className="execution-summary"
      >
        <Activity size={15} strokeWidth={1.7} aria-hidden />
        <span>{segments.length > 0 ? segments.join(" · ") : "Execution details"}</span>
        <ChevronDown size={14} aria-hidden className={expanded ? "tool-chevron is-open" : "tool-chevron"} />
      </button>
      {expanded ? (
        <div
          data-testid="process-block"
          className="execution-events"
        >
          {turn.items.map((item, index) =>
            item.kind === "text" ? (
              <p key={index} className="whitespace-pre-wrap text-sm text-gray-500">
                {item.text}
              </p>
            ) : (
              <ToolCallCard key={item.call.id} call={item.call} />
            )
          )}
        </div>
      ) : null}
    </div>
  );
}
