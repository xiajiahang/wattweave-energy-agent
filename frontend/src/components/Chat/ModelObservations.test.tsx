import {render, screen} from '@testing-library/react';
import {expect, it} from 'vitest';
import {ModelObservations} from './ModelObservations';
import type {ObservationPage} from '../../api/client';

it('hides disabled data and distinguishes missing metrics from zero', () => {
  const {rerender} = render(<ModelObservations data={{enabled: false, turns: []}} />);
  expect(screen.queryByText('模型调用观测')).toBeNull();
  const data: ObservationPage = {enabled: true, turns: [{turn_id:'t', status:'completed',
    turn_first_answer_ms: null, turn_duration_ms: 0, incomplete: false,
    calls: [{model_call_id:'c', model:'gpt-6-sol', call_purpose:'agent', status:'completed',
      model_ttft_ms: null, first_answer_ms: 0, model_duration_ms: 0,
      first_output_kind: null, summary_status:'returned', reasoning_summary:['Check evidence.'],
      usage:{input_tokens:0, output_tokens:null, total_tokens:null, cached_input_tokens:null, reasoning_tokens:null},
      composition:{status:'available', estimated_input_tokens:2, actual_delta_tokens:-2,
        encoding:'o200k_base', fallback:true, groups:[{name:'user_messages', estimated_tokens:2, share:1}]}}]}]};
  rerender(<ModelObservations data={data} />);
  expect(screen.getByText('模型调用观测')).toBeInTheDocument();
  expect(screen.getByText('Check evidence.')).toBeInTheDocument();
  expect(screen.getByText(/首输出：未采集/)).toBeInTheDocument();
  expect(screen.getByText(/正文：0 ms/)).toBeInTheDocument();
  expect(screen.getByText('100.0%')).toBeInTheDocument();
});
