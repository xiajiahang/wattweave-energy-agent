import { Component, lazy, Suspense, useEffect, useState, useRef, type ReactNode } from 'react';
import type { PresentationEvent } from '../../state/presentationTypes';
import { Skeleton } from '../ui/skeleton';

const loadChart = () => import('./EnergyPresentation');
const Chart = lazy(() => loadChart().then(m => ({default: m.EnergyPresentation})));
const unavailable = '图表暂时无法展示 / Chart unavailable';

export function PresentationPlaceholder({ component, drawing = false }: {
  component: PresentationEvent['component']; drawing?: boolean;
}) {
  return <div className={`energy-pending energy-pending-${component}`} role="status" aria-live="polite" aria-busy="true">
    <div aria-hidden="true" className="energy-placeholder-content">
      <Skeleton className="h-5 w-28" />
      <Skeleton className="h-3 w-48" />
      <Skeleton className={component === 'energy_composition' ? 'energy-placeholder-composition' : 'energy-placeholder-trend'} />
    </div>
    <span className="energy-loading-label">{drawing ? '正在绘制图表 / Drawing chart' : '正在准备图表 / Preparing chart'}</span>
  </div>;
}

class ChartBoundary extends Component<{children: ReactNode}, {failed: boolean}> {
  state = {failed: false};
  static getDerivedStateFromError() { return {failed: true}; }
  render() { return this.state.failed ? <div className="energy-pending" role="status">{unavailable}</div> : this.props.children; }
}

function ReadyChart({event, component}: {event: PresentationEvent; component: PresentationEvent['component']}) {
  const root = useRef<HTMLDivElement>(null);
  const [laidOut, setLaidOut] = useState(false);
  const [drawing, setDrawing] = useState(false);
  useEffect(() => {
    const node = root.current;
    if (!node) return;
    let frame = 0;
    let nextFrame = 0;
    let disposed = false;
    const check = () => {
      if (disposed) return;
      const svg = node.querySelector('svg.recharts-surface');
      if (!svg || svg.getBoundingClientRect().width <= 0 || svg.getBoundingClientRect().height <= 0) return;
      cancelAnimationFrame(frame);
      cancelAnimationFrame(nextFrame);
      frame = requestAnimationFrame(() => {
        nextFrame = requestAnimationFrame(() => { if (!disposed) setLaidOut(true); });
      });
    };
    const resize = typeof ResizeObserver === 'undefined' ? undefined : new ResizeObserver(check);
    resize?.observe(node);
    const mutations = new MutationObserver(check);
    mutations.observe(node, {childList:true, subtree:true, attributes:true});
    const timer = window.setTimeout(() => setDrawing(true), 300);
    check();
    return () => {
      disposed = true;
      resize?.disconnect(); mutations.disconnect(); clearTimeout(timer);
      cancelAnimationFrame(frame); cancelAnimationFrame(nextFrame);
    };
  }, [event.block_id, event.revision]);
  return <div className="energy-ready-slot" aria-busy={!laidOut}>
    {!laidOut && <PresentationPlaceholder component={component} drawing={drawing} />}
    <div ref={root} className={laidOut ? undefined : 'energy-chart-measuring'} aria-hidden={!laidOut}>
      <Suspense fallback={null}><Chart event={event} /></Suspense>
    </div>
  </div>;
}

/** Local loading never participates in the server tool lifecycle. */
export function PresentationSlot({event, component}: {
  event?: PresentationEvent; component: PresentationEvent['component'];
}) {
  useEffect(() => {
    if (!event || event.status === 'PENDING') void loadChart().catch(() => {});
  }, [event?.status]);
  if (!event || event.status === 'PENDING') return <PresentationPlaceholder component={component} />;
  if (event.status !== 'READY') return <div className="energy-pending" role="status">
    {event.status === 'CANCELED' ? '已停止生成 / Generation stopped' : unavailable}
  </div>;
  return <ChartBoundary><ReadyChart key={`${event.block_id}:${event.revision}`} event={event} component={component} /></ChartBoundary>;
}
