/** One reducer for live custom events and saved historical snapshots. */
import type { PresentationAnswer, PresentationEvent } from './presentationTypes';
import { messageText, splitThink, type AgentMessage } from './agentState';

export interface PresentationState {
  answers: Record<string, PresentationAnswer>;
  components: Record<string, PresentationEvent>;
}
export const emptyPresentations = (): PresentationState => ({ answers: {}, components: {} });

/** Display token text immediately; the server owns the durable block IDs/order.
 * after_model publishes anchors only after a whole model response. Until then,
 * derive transient text positions within an already confirmed UI answer.
 */
export function liveAnswer(answer: PresentationAnswer, messages: AgentMessage[]): PresentationAnswer {
  if (answer.status !== 'GENERATING') return answer;
  const start = messages.findIndex(m => m.type === 'human' && m.id === answer.human_message_id);
  if (start < 0) return answer;
  const next = messages.findIndex((m,i) => i > start && m.type === 'human');
  const current = messages.slice(start + 1, next < 0 ? undefined : next);
  const position = (block: PresentationAnswer['blocks'][number]) => current.findIndex(m =>
    block.kind === 'text' ? m.id === block.message_id : m.tool_calls?.some(c => c.id === block.call_id));
  const anchors = answer.blocks.map(position).filter(i => i >= 0);
  if (!anchors.length) return answer;
  const boundary = Math.min(...anchors);
  const known = new Set(answer.blocks.filter(b => b.kind === 'text').map(b => b.message_id));
  const pending = current.flatMap((m,i) => i >= boundary && m.type === 'ai' && m.id && !known.has(m.id)
    && splitThink(messageText(m)).visible ? [{kind:'text' as const, block_id:`stream-text:${m.id}`,
      message_id:m.id, order:0}] : []);
  if (!pending.length) return answer;
  const blocks = [...answer.blocks].sort((a,b) => a.order - b.order);
  for (const block of pending) {
    const at = position(block);
    const before = blocks.findIndex(b => position(b) > at || (position(b) === at && b.kind === 'component'));
    blocks.splice(before < 0 ? blocks.length : before, 0, block);
  }
  return {...answer, blocks: blocks.map((b,order) => ({...b,order}))};
}

export function applyPresentation(state: PresentationState, raw: unknown): PresentationState {
  if (!raw || typeof raw !== 'object') return state;
  const data = raw as Record<string, unknown>;
  if (data.type === 'answer_manifest' && data.event_version === 1 && data.answer) {
    const answer = data.answer as PresentationAnswer;
    if (!answer.answer_id || !Array.isArray(answer.blocks) || !Number.isInteger(answer.revision)) return state;
    if ((state.answers[answer.answer_id]?.revision ?? 0) >= answer.revision) return state;
    return { ...state, answers: { ...state.answers, [answer.answer_id]: answer } };
  }
  if (data.type === 'presentation' && typeof data.block_id === 'string' && typeof data.answer_id === 'string'
      && typeof data.revision === 'number' && typeof data.order === 'number') {
    const event = data as unknown as PresentationEvent;
    if ((state.components[event.block_id]?.revision ?? 0) >= event.revision) return state;
    return { ...state, components: { ...state.components, [event.block_id]: event } };
  }
  return state;
}

export function restoreManifests(state: PresentationState, answers: PresentationAnswer[]): PresentationState {
  return answers.reduce((current, answer) => applyPresentation(current, {
    type: 'answer_manifest', event_version: 1, answer,
  }), state);
}

export function formatNumber(value: number | null): string {
  return value === null ? '—' : String(value);
}

export function copyComponent(event: PresentationEvent): string {
  if (event.status !== 'READY' || event.event_version !== 1 || event.component_version !== 1) return '';
  const p = event.payload;
  const period = `${p.period.start} – ${p.period.end} [start, end) · ${p.period.timezone}`;
  if ('chartKind' in p) {
    if (p.chartKind === 'COMPARISON_BAR') return `${p.label} (${p.unit})\n${period}\nBaseline: ${p.baselinePeriod.start} – ${p.baselinePeriod.end}\nAligned by period start\n` + p.rows.map(r => [r.target,r.baseline].map(b => b ? `[${b.start}, ${b.end})\t${formatNumber(b.value)} ${p.unit}` : '—').join(' | ')).join('\n');
    if (p.chartKind === 'PRICE_STEP') return `${p.label} (${p.currency} · ${p.unit})\n${period}\n` + p.intervals.map(i => `[${i.start}, ${i.end})\t${formatNumber(i.value)} ${p.unit}${i.publishedAt ? ` · ${i.publishedAt}` : ''}`).join('\n');
    if (p.chartKind === 'COMPOSITION_STACK') return `${p.label} (${p.unit})\n${period}\n` + p.buckets.map(b => `[${b.start}, ${b.end})\t${formatNumber(b.totalValue)} ${p.unit}\n` + b.components.map(c => `${c.label}: ${c.value} ${p.unit} · ${formatNumber(c.sharePercent)}%`).join('\n')).join('\n');
  }
  if (event.component === 'energy_composition' && 'components' in event.payload) {
    const c = event.payload;
    return `${c.label}: ${formatNumber(c.totalValue)} ${c.unit}\n${period}\n` +
      c.components.map(path => `${path.label}\t${formatNumber(path.value)} ${c.unit}\t${path.sharePercent === null ? '—' : `${formatNumber(path.sharePercent)}%`}`).join('\n');
  }
  const trend = event.payload;
  if (!('series' in trend)) return '';
  return period + '\n' + trend.series.map(s => s.label + ` (${s.unit})\n` +
    ('points' in s ? s.points.map(p => `${p.time}\t${formatNumber(p.value)}`).join('\n') :
      s.buckets.map(b => `[${b.start}, ${b.end})\t${formatNumber(b.value)}`).join('\n'))).join('\n');
}

export function copyAnswer(answer: PresentationAnswer, state: PresentationState, messages: AgentMessage[]): string {
  return [...answer.blocks].sort((a, b) => a.order - b.order).map(block => {
    if (block.kind === 'text') {
      const message = messages.find(m => m.id === block.message_id);
      return message ? splitThink(messageText(message)).visible : '';
    }
    const event = state.components[block.block_id];
    return event ? copyComponent(event) : '';
  }).filter(Boolean).join('\n\n');
}
