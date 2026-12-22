import {expect, it} from 'vitest';
import {toolProgress, updateToolTasks} from './toolProgress';
it('tracks concurrent tool tasks and clears only the completed task', () => {
  let state = updateToolTasks({}, {id:'a',name:'tools',input:[{name:'get_plant_timeseries'}]});
  state = updateToolTasks(state, {id:'b',name:'tools',input:[{name:'get_plant_configuration'}]});
  expect(toolProgress(state)).toContain('historical energy data and battery settings');
  state = updateToolTasks(state, {id:'a',name:'tools',result:[]});
  expect(toolProgress(state)).not.toContain('historical');
  expect(toolProgress(updateToolTasks(state, {id:'b',name:'tools',error:'failed'}))).toBeUndefined();
});
it('does not expose machine names or duplicate presentation work', () => {
  expect(toolProgress({a:['present_energy_trend']})).toBeUndefined();
  expect(toolProgress({a:['read_file']})).not.toContain('read_file');
  expect(updateToolTasks({}, {name:'model',id:'a',input:[]})).toEqual({});
});

it('retains the last finished step between tool execution and the answer', async () => {
  const {updateProgress, progressText} = await import('./toolProgress');
  let state = updateProgress({active:{}}, {id:'a',name:'tools',input:[{name:'get_plant_timeseries'}]});
  state = updateProgress(state, {id:'a',name:'tools',result:[]});
  expect(progressText(state)).toBe('Energy data check finished. Preparing your answer…');
  state = updateProgress(state, {id:'b',name:'tools',input:[{name:'get_plant_configuration'}]});
  expect(progressText(state)).toBe('Checking battery settings…');
  expect(progressText({active:{}})).toBeUndefined();
});
