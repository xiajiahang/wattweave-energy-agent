import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it } from 'vitest';
import { EnergyPresentation, hasGap } from './EnergyPresentation';
import { composition, coverage, trend } from '../../state/presentation.fixtures';

it('breaks lines for known missing intervals, null and incomplete gap coverage', async () => {
  expect(hasGap('2026-10-04T18:00:00+08:00','2026-10-04T19:00:00+08:00',coverage)).toBe(true);
  expect(hasGap('2026-10-04T19:00:00+08:00','2026-10-04T19:55:00+08:00',coverage)).toBe(false);
  expect(hasGap('2026-10-04T19:00:00+08:00','2026-10-04T19:55:00+08:00',{...coverage,missingPeriodsComplete:false})).toBe(true);
  const { container } = render(<EnergyPresentation event={trend} />);
  for (const path of container.querySelectorAll('.recharts-line-curve')) expect(path.getAttribute('d')).not.toMatch(/L/);
  expect(container.querySelectorAll('.recharts-line-dot')).toHaveLength(2);
  for (const dot of container.querySelectorAll('.recharts-line-dot')) expect(dot).toHaveAttribute('fill', 'var(--energy-soc)');
  fireEvent.focus(screen.getByRole('application'));
  expect(await screen.findByText('80 %')).toBeInTheDocument();
  expect(screen.queryByText('查看数据')).not.toBeInTheDocument();
  expect(screen.queryByRole('table')).not.toBeInTheDocument();
});

it('retains zero components and handles total zero without a proportion bar', () => {
  const { container, rerender } = render(<EnergyPresentation event={composition} />);
  expect(container.querySelectorAll('.energy-composition-list li')).toHaveLength(3);
  expect(screen.getByText('0 kWh')).toBeInTheDocument();
  if (composition.status !== 'READY' || composition.component !== 'energy_composition' || !('components' in composition.payload)) throw new Error();
  rerender(<EnergyPresentation event={{...composition,payload:{...composition.payload,totalValue:0,
    components:composition.payload.components.map(c => ({...c,value:0,sharePercent:null}))}}} />);
  expect(container.querySelector('.energy-donut')).toBeNull();
  expect(within(container.querySelector('.energy-composition-list') as HTMLElement).getAllByText('—')).toHaveLength(3);
});

it('shows an unsupported historical version without requerying', () => {
  render(<EnergyPresentation event={{...trend,component_version:2} as unknown as typeof trend} />);
  expect(screen.getByRole('status')).toHaveTextContent('cannot be displayed');
});

it('renders null time buckets as missing without a raw data footer', () => {
  const bucket = {...trend,status:'READY' as const,component:'energy_trend' as const,
    payload:{period:trend.status==='READY' ? trend.payload.period : (()=>{throw new Error()})(),
      chartKind:'BUCKET_BAR' as const,granularity:'HOUR' as const,
      series:[{metric:'loadEnergy',label:'家庭用电量',unit:'kWh',buckets:[
        {start:'2026-10-04T18:00:00+08:00',end:'2026-10-04T19:00:00+08:00',value:0},
        {start:'2026-10-04T19:00:00+08:00',end:'2026-10-04T20:00:00+08:00',value:null}]}]}};
  const { container }=render(<EnergyPresentation event={bucket} />);
  expect(container.querySelectorAll('.recharts-reference-dot')).toHaveLength(1);
  expect(screen.queryByText('查看数据')).not.toBeInTheDocument();
  expect(screen.queryByRole('table')).not.toBeInTheDocument();
});

it('uses friendly bilingual source labels and selects rows without an overlapping tooltip', () => {
  const { container, rerender } = render(<EnergyPresentation event={composition} />);
  const list = within(container.querySelector('.energy-composition-list') as HTMLElement);
  const solar = list.getByRole('button', { name: /光伏供电/ });
  fireEvent.click(solar);
  expect(solar).toHaveAttribute('aria-pressed', 'true');
  expect(container.querySelector('.recharts-tooltip-wrapper')).toBeNull();
  if (composition.status !== 'READY' || composition.component !== 'energy_composition' || !('components' in composition.payload)) throw Error();
  rerender(<EnergyPresentation event={{...composition, payload:{...composition.payload,label:'Household consumption'}}} />);
  expect(list.getByRole('button', { name: /Solar supply/ })).toBeInTheDocument();
});

it('distinguishes destinations for generation breakdown and sources for battery charging', () => {
  if (composition.status !== 'READY' || composition.component !== 'energy_composition' || !('components' in composition.payload)) throw Error();
  const paths = composition.payload.components;
  const { container, rerender } = render(<EnergyPresentation event={{...composition,payload:{...composition.payload,
    components:paths.map((c,i)=>({...c,from:'PV',to:(["LOAD","GRID","ESS"] as const)[i]}))}}} />);
  const list = within(container.querySelector('.energy-composition-list') as HTMLElement);
  expect(list.getByRole('button',{name:/家庭用电/})).toBeInTheDocument();
  expect(list.getByRole('button',{name:/电网售电/})).toBeInTheDocument();
  expect(list.getByRole('button',{name:/电池充电/})).toBeInTheDocument();
  rerender(<EnergyPresentation event={{...composition,payload:{...composition.payload,
    components:paths.map(c=>({...c,to:'ESS'}))}}} />);
  expect(list.getByRole('button',{name:/光伏供电/})).toBeInTheDocument();
  expect(list.getByRole('button',{name:/电网购电/})).toBeInTheDocument();
});

it('connects valid segments on both sides of a real missing interval', () => {
  if (trend.status !== 'READY' || trend.component !== 'energy_trend' || trend.payload.chartKind !== 'POINT_LINE') throw Error();
  const start = '2026-10-04T18:00:00+08:00';
  const payload = {...trend.payload,
    series:[{...trend.payload.series[0], coverage:{...coverage,missingPeriodsComplete:true,
      missingPeriods:[{start:'2026-10-04T18:10:00+08:00',end:'2026-10-04T18:15:00+08:00'}]},
      points:[{time:start,value:80},{time:'2026-10-04T18:05:00+08:00',value:75},
        {time:'2026-10-04T18:15:00+08:00',value:60},{time:'2026-10-04T18:20:00+08:00',value:55}]}]};
  const {container} = render(<EnergyPresentation event={{...trend,payload}} />);
  const curves = container.querySelectorAll('.recharts-line-curve');
  expect(curves).toHaveLength(2);
  for (const curve of curves) expect(curve.getAttribute('d')).toContain('L');
});


it('connects native samples despite contradictory legacy coverage, without bridging missing samples', () => {
  if (trend.status !== 'READY' || trend.component !== 'energy_trend' || trend.payload.chartKind !== 'POINT_LINE') throw Error();
  const payload = {...trend.payload, sampling:{...trend.payload.sampling,sourceInterval:'5m'},
    series:[{...trend.payload.series[0],coverage:{...coverage,missingPeriodsComplete:true,
      missingPeriods:[{start:'2026-10-04T18:00:00+08:00',end:'2026-10-04T19:00:00+08:00'}]},
      points:[{time:'2026-10-04T18:00:00+08:00',value:80},{time:'2026-10-04T18:05:00+08:00',value:75},
        {time:'2026-10-04T18:15:00+08:00',value:60},{time:'2026-10-04T18:20:00+08:00',value:55}]}]};
  const {container} = render(<EnergyPresentation event={{...trend,payload}} />);
  const curves=container.querySelectorAll('.recharts-line-curve');
  expect(curves).toHaveLength(2);
  for(const curve of curves) expect(curve.getAttribute('d')).toContain('L');
});
