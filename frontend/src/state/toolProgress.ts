export type ActiveTools = Record<string, string[]>;
const labels: Record<string, string> = {
  get_plant_context: 'plant information',
  get_plant_snapshot: 'current generation and consumption',
  get_plant_configuration: 'battery settings',
  get_plant_timeseries: 'historical energy data',
  get_plant_events: 'device events',
  get_plant_statistics: 'energy statistics',
  diagnose_plant_behavior: 'energy operation',
};
export function updateToolTasks(previous: ActiveTools, raw: unknown): ActiveTools {
  if (!raw || typeof raw !== 'object') return previous;
  const task = raw as Record<string, unknown>;
  if (task.name !== 'tools' || typeof task.id !== 'string') return previous;
  const next = {...previous};
  if ('input' in task && Array.isArray(task.input)) {
    next[task.id] = task.input.flatMap(call => typeof call?.name === 'string' ? [call.name] : []);
  } else if ('result' in task || 'error' in task) delete next[task.id];
  return next;
}
export function toolProgress(tools: ActiveTools): string | undefined {
  const names = [...new Set(Object.values(tools).flat())].filter(name => !name.startsWith('present_energy_'));
  if (!names.length) return undefined;
  const steps = [...new Set(names.map(name => labels[name] ?? 'relevant information'))];
  return steps.length > 2 ? 'Checking energy data…' : `Checking ${steps.join(' and ')}…`;
}

export interface ToolProgressState { active: ActiveTools; completed?: string[]; }
export function updateProgress(previous: ToolProgressState, raw: unknown): ToolProgressState {
  const active = updateToolTasks(previous.active, raw);
  if (active === previous.active) return previous;
  const task = raw as Record<string, unknown>;
  const finished = previous.active[String(task.id)];
  return {active, completed: finished && !('input' in task) && finished.some(name => !name.startsWith('present_energy_')) ? finished : previous.completed};
}
export function progressText(state: ToolProgressState): string | undefined {
  const active = toolProgress(state.active);
  if (active) return active;
  if (!state.completed) return undefined;
  const energy = state.completed.some(name => name.startsWith('get_plant_'));
  const diagnosis = state.completed.includes('diagnose_plant_behavior');
  return `${energy ? 'Energy data check finished.' : diagnosis ? 'Energy diagnosis finished.' : 'Information check finished.'} Preparing your answer…`;
}
