import {act, render, screen} from '@testing-library/react';
import {expect, it, vi} from 'vitest';
import {PresentationSlot} from './PresentationSlot';
import {trend} from '../../state/presentation.fixtures';
vi.mock('./EnergyPresentation', () => ({EnergyPresentation: () => <svg className="recharts-surface" data-testid="plot" />}));
it('retains a skeleton until an actual chart has dimensions and paint opportunities', async () => {
  vi.useFakeTimers();
  const rect = vi.spyOn(Element.prototype, 'getBoundingClientRect').mockReturnValue({width:320,height:224} as DOMRect);
  render(<PresentationSlot event={trend} component="energy_trend" />);
  expect(screen.getByText('正在准备图表 / Preparing chart')).toBeInTheDocument();
  await act(async () => { await vi.dynamicImportSettled(); });
  await act(async () => { await vi.advanceTimersByTimeAsync(80); });
  expect(screen.queryByText('正在准备图表 / Preparing chart')).toBeNull();
  expect(screen.getByTestId('plot').parentElement).not.toHaveAttribute('aria-hidden','true');
  rect.mockRestore(); vi.useRealTimers();
});
