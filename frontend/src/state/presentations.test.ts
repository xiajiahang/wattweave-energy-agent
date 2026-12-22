import { expect, it } from 'vitest';
import { applyPresentation, copyAnswer, emptyPresentations, liveAnswer } from './presentations';

import { answer, composition, trend } from './presentation.fixtures';

it('uses stable IDs and ignores old or repeated revisions', () => {
  let state = applyPresentation(emptyPresentations(), trend);
  state = applyPresentation(state, {...trend,status:'PENDING',revision:1,payload:undefined});
  state = applyPresentation(state, {...trend,block_id:'chart-2',order:3});
  expect(Object.keys(state.components)).toHaveLength(2);
  expect(state.components.chart.status).toBe('READY');
  expect(applyPresentation(state, trend)).toBe(state);
  const restored = applyPresentation(emptyPresentations(), trend);
  expect(restored.components.chart).toEqual(state.components.chart);
});

it('copies ordered complete data including null, zero, offsets and original precision', () => {
  let state = applyPresentation(emptyPresentations(),composition);
  state = applyPresentation(state,trend);
  const text = copyAnswer(answer,state,[{id:'intro',type:'ai',content:'<think>secret</think>SOC 下降。'}]);
  expect(text.startsWith('SOC 下降。')).toBe(true);
  expect(text).toContain('80'); expect(text).toContain('\t—');
  expect(text).toContain('0 kWh'); expect(text).toContain('33.33333%');
  expect(text).toContain('+08:00'); expect(text).not.toContain('secret');
  expect(text).not.toContain('call-1'); expect(text).not.toContain('result_ref');
});

it('keeps live text within the confirmed answer boundary and current human turn', () => {
  const generating = {...answer,status:'GENERATING' as const,blocks:[answer.blocks[1]]};
  const messages = [
    {type:'human',id:'human',content:'question'},
    {type:'ai',id:'process',content:'process text'},
    {type:'ai',id:'chart-call',content:'',tool_calls:[{id:'call-1'}]},
    {type:'ai',id:'reasoning',content:'<think>hidden'},
    {type:'ai',id:'tail',content:'visible tail'},
    {type:'human',id:'next',content:'next question'},
    {type:'ai',id:'next-answer',content:'other answer'},
  ];
  expect(liveAnswer(generating,messages).blocks.map(b=>b.kind==='text'?b.message_id:b.call_id))
    .toEqual(['call-1','tail']);
  expect(liveAnswer(answer,messages)).toBe(answer);
  expect(generating.blocks).toHaveLength(1);
});

it('inserts live text before its own confirmed component and reconciles server text anchors', () => {
  const generating = {...answer,status:'GENERATING' as const,blocks:[answer.blocks[1],answer.blocks[2]]};
  const messages = [
    {type:'human',id:'human',content:'question'},
    {type:'ai',id:'first',content:'',tool_calls:[{id:'call-1'}]},
    {type:'ai',id:'second',content:'Between charts',tool_calls:[{id:'call-2'}]},
  ];
  const live = liveAnswer(generating,messages);
  expect(live.blocks.map(b=>b.kind)).toEqual(['component','text','component']);
  const saved = {...generating,blocks:live.blocks.map(b=>b.kind==='text'?{...b,block_id:'saved'}:b)};
  expect(liveAnswer(saved,messages)).toBe(saved);
});
