import { useState } from "react";
import { Check, ChevronDown, CircleAlert, LoaderCircle } from "lucide-react";
import type { ToolCallView } from "../../state/agentState";

const STATUS_LABEL = { running: "Running", success: "Completed", error: "Failed" };
function JsonSection({ label, value }: { label: string; value: unknown }) {
  let display = value;
  if (typeof value === "string") { try { display = JSON.parse(value); } catch { /* Plain text result. */ } }
  return <section className="tool-json-section"><h3>{label}</h3><pre>{typeof display === "string" ? display : JSON.stringify(display, null, 2)}</pre></section>;
}
export function ToolCallCard({ call }: { call: ToolCallView }) {
  const [open, setOpen] = useState(false);
  const expandable = call.status !== "running";
  const Icon = call.status === "running" ? LoaderCircle : call.status === "success" ? Check : CircleAlert;
  return <div data-testid="tool-call-card" className="tool-event" data-status={call.status}>
    <button type="button" data-testid="tool-call-toggle" aria-expanded={open && expandable}
      disabled={!expandable} onClick={() => setOpen(!open)} className="tool-event-toggle">
      <span className="tool-event-icon"><Icon size={15} strokeWidth={1.8} /></span>
      <span className="tool-event-name">{call.name}</span>
      <span data-testid="tool-call-status" className="tool-event-status">{STATUS_LABEL[call.status]}</span>
      {expandable ? <ChevronDown size={14} className={open ? "tool-chevron is-open" : "tool-chevron"} /> : <span className="tool-chevron-placeholder" />}
    </button>
    {open && expandable ? <div data-testid="tool-call-detail" className="tool-event-detail">
      <JsonSection label="Input" value={call.args} />
      {call.result !== undefined ? <JsonSection label="Output" value={call.result} /> : null}
    </div> : null}
  </div>;
}
