import { render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { MessageList } from './MessageList';
import { applyPresentation, emptyPresentations } from '../../state/presentations';
import { answer, composition, trend } from '../../state/presentation.fixtures';

it('renders mixed blocks in order without repeating answer text in process', async () => {
  let state = applyPresentation(emptyPresentations(), {type:'answer_manifest',event_version:1,answer});
  state = applyPresentation(applyPresentation(state,trend),composition);
  const { container } = render(<MessageList messages={[{id:'human',type:'human',content:'问题'},
    {id:'intro',type:'ai',content:'下降 60 个百分点。',tool_calls:[{id:'call-1',name:'present_energy_trend'}]}]}
    presentations={state} onRetry={vi.fn()} onRate={vi.fn()} onRemove={vi.fn()} />);
  expect(screen.getAllByText('下降 60 个百分点。')).toHaveLength(1);
  // Loading the actual chart library can exceed Testing Library's 1s default
  // when the full suite transforms modules concurrently.
  await screen.findByTestId('energy-trend', {}, {timeout:5000});
  expect(container.querySelectorAll('[data-testid="message-assistant"]')).toHaveLength(1);
  expect(container.querySelector('[data-testid="energy-trend"]')?.compareDocumentPosition(
    container.querySelector('[data-testid="energy-composition"]')!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  expect(screen.getByRole('button',{name:'Good response'})).toBeInTheDocument();
});

it('renders a pure component answer and disables feedback on stopped answers', async () => {
  let state = applyPresentation(emptyPresentations(), {type:'answer_manifest',event_version:1,
    answer:{...answer,status:'STOPPED',blocks:answer.blocks.filter(b=>b.kind==='component')}});
  state = applyPresentation(applyPresentation(state,trend),composition);
  render(<MessageList messages={[{id:'human',type:'human',content:'问题'}]} presentations={state}
    onRetry={vi.fn()} onRate={vi.fn()} onRemove={vi.fn()} />);
  expect(await screen.findByTestId('energy-trend', {}, {timeout:5000})).toBeInTheDocument();
  expect(screen.getByRole('button',{name:'Copy response'})).toBeInTheDocument();
  expect(screen.queryByRole('button',{name:'Good response'})).toBeNull();
});

it('shows the preparation shell synchronously while data is pending', () => {
  let state = applyPresentation(emptyPresentations(), {type:'answer_manifest',event_version:1,
    answer:{...answer,status:'GENERATING'}});
  state = applyPresentation(state, {...trend,status:'PENDING'});
  render(<MessageList messages={[{id:'human',type:'human',content:'问题'}]} presentations={state} onRetry={vi.fn()} />);
  expect(screen.getAllByText('正在准备图表 / Preparing chart').length).toBeGreaterThan(0);
});

it('keeps canceled and failed cards visible in their answer position', () => {
  let state = applyPresentation(emptyPresentations(), {type:'answer_manifest',event_version:1,answer});
  state = applyPresentation(state, {...trend,status:'CANCELED'});
  state = applyPresentation(state, {...composition,status:'FAILED',message:'internal failure'});
  render(<MessageList messages={[{id:'human',type:'human',content:'问题'}]} presentations={state} onRetry={vi.fn()} />);
  expect(screen.getByText('已停止生成 / Generation stopped')).toBeInTheDocument();
  expect(screen.getByText('图表暂时无法展示 / Chart unavailable')).toBeInTheDocument();
  expect(screen.queryByText('internal failure')).toBeNull();
});

it('styles and aligns Markdown tables in component answers', () => {
  const state = applyPresentation(emptyPresentations(), {type:'answer_manifest',event_version:1,answer});
  render(<MessageList messages={[{id:'human',type:'human',content:'Costs'},
    {id:'intro',type:'ai',content:'| Item | EUR |\n| --- | ---: |\n| Purchases | 41.58 |'}]}
    presentations={state} onRetry={vi.fn()} />);
  const table = screen.getByRole('table');
  expect(table).toHaveClass('answer-table');
  expect(table.querySelector('td:last-child')).toHaveStyle({textAlign:'right'});
  expect(table.parentElement).toHaveClass('overflow-x-auto');
});
