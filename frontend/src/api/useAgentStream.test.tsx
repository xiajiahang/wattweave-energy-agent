import { act, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { useAgentStream } from './useAgentStream';
import { answer, trend } from '../state/presentation.fixtures';

const mock = vi.hoisted(() => ({options: {} as Record<string,unknown>, messages: [] as unknown[], values:{} as Record<string,unknown>, getPresentations:vi.fn(), cancelRun:vi.fn(), getThreadState:vi.fn()}));
vi.mock('@langchain/langgraph-sdk/react',()=>({useStream:(options: Record<string,unknown>)=>{
  mock.options=options;return {messages:mock.messages,values:mock.values,isLoading:false,error:null,submit:vi.fn(),stop:vi.fn()};
}}));
vi.mock('./client',()=>({absoluteApiUrl:()=>'/api',authHeaders:()=>({}),getPresentations:mock.getPresentations,
  cancelRun:mock.cancelRun,getThreadState:mock.getThreadState}));
function Harness({thread}:{thread:string}) {
  const stream=useAgentStream(thread,vi.fn());
  return <div data-testid="components">{Object.keys(stream.presentations.components).join(',')}</div>;
}
it('drops historical responses and live events from the previous conversation',async()=>{
  let resolveOld!: (events:unknown[])=>void;
  mock.getPresentations.mockImplementation((thread:string)=>thread==='old' ? new Promise(resolve=>{resolveOld=resolve;}) : Promise.resolve([]));
  mock.values={answer_manifest:[answer]};
  const {rerender}=render(<Harness thread="old" />);
  const oldCustom=mock.options.onCustomEvent as (data:unknown)=>void;
  const oldMetadata=mock.options.onMetadataEvent as (data:unknown)=>void;
  mock.values={answer_manifest:[]};
  rerender(<Harness thread="new" />);
  await act(async()=>{resolveOld([trend]);oldCustom(trend);});
  expect(screen.getByTestId('components')).toBeEmptyDOMElement();
  mock.getThreadState.mockResolvedValue({values:{answer_manifest:[]}});
  const newMetadata=mock.options.onMetadataEvent as (data:unknown)=>void;
  newMetadata({run_id:'new-run'});
  oldMetadata({run_id:'old-run'});
  await act(async()=>{
    (mock.options.onStop as (args:unknown)=>void)({mutate:vi.fn()});
  });
  expect(mock.cancelRun).toHaveBeenCalledWith('new','new-run');
});

it('uses safe fixed text for connection failures and suppresses duplicate errors', () => {
  mock.values = {};
  const onError = vi.fn();
  function Errors() { useAgentStream('errors', onError); return null; }
  render(<Errors />);
  act(() => {
    (mock.options.onError as (error: unknown) => void)(new Error('private socket failure'));
    (mock.options.onError as (error: unknown) => void)(new Error('duplicate'));
  });
  expect(onError).toHaveBeenCalledTimes(1);
  expect(String(onError.mock.calls[0][0])).toBe('Error: 本次处理遇到问题，暂时无法完成，请稍后重试。');
});

it('preserves server partial-answer error text and does not turn cancellation into failure', () => {
  const onError = vi.fn();
  let api!: ReturnType<typeof useAgentStream>;
  function Errors() { api = useAgentStream('cancel', onError); return null; }
  render(<Errors />);
  act(() => (mock.options.onError as (error: unknown) => void)(
    new Error('本次处理遇到问题，回答尚未完成，请稍后重试。')));
  expect(String(onError.mock.calls[0][0])).toContain('回答尚未完成');
  act(() => { api.submit('new turn'); api.stop(); });
  act(() => (mock.options.onError as (error: unknown) => void)(new Error('aborted')));
  expect(onError).toHaveBeenCalledTimes(1);
});


it('distinguishes partial current answers from history on a connection error', () => {
  const onError = vi.fn();
  function Errors() { useAgentStream('partial', onError); return null; }
  mock.messages = [
    {type: 'human', content: 'old'}, {type: 'ai', content: 'old answer'},
    {type: 'human', content: 'current'}, {type: 'ai', content: '已输出的部分回答'},
  ];
  const {unmount} = render(<Errors />);
  act(() => (mock.options.onError as (error: unknown) => void)(new Error('connection lost')));
  expect(String(onError.mock.calls[0][0])).toContain('回答尚未完成');
  unmount();
  onError.mockClear();
  mock.messages = mock.messages.slice(0, 3);
  render(<Errors />);
  act(() => (mock.options.onError as (error: unknown) => void)(new Error('connection lost')));
  expect(String(onError.mock.calls[0][0])).toContain('暂时无法完成');
  mock.messages = [];
});
