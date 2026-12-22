import {act, render, screen} from '@testing-library/react';
import {expect, it, vi} from 'vitest';
import {ProgressHint} from './ProgressHint';
it('skips transient steps and hides immediately on completion', () => {
  vi.useFakeTimers();
  const {rerender} = render(<ProgressHint scope="a" text="Thinking…" />);
  rerender(<ProgressHint scope="a" text="Checking settings…" />);
  act(() => vi.advanceTimersByTime(300));
  rerender(<ProgressHint scope="a" text="Checking energy data…" />);
  act(() => vi.advanceTimersByTime(300));
  expect(screen.getByRole('status')).toHaveTextContent('Thinking…');
  act(() => vi.advanceTimersByTime(400));
  expect(screen.getByRole('status')).toHaveTextContent('Checking energy data…');
  expect(screen.queryByText('Checking settings…')).toBeNull();
  rerender(<ProgressHint scope="a" />);
  expect(screen.queryByRole('status')).toBeNull();
  rerender(<ProgressHint scope="b" text="Checking settings…" />);
  expect(screen.queryByText('Checking energy data…')).toBeNull();
  vi.useRealTimers();
});

it('shows a finished step immediately even when its active step was brief', () => {
  const {rerender} = render(<ProgressHint scope="a" text="Thinking…" />);
  rerender(<ProgressHint scope="a" text="Checking energy data…" />);
  rerender(<ProgressHint scope="a" text="Energy data check finished. Preparing your answer…" />);
  expect(screen.getByRole('status')).toHaveTextContent('Energy data check finished.');
  rerender(<ProgressHint scope="a" />);
  expect(screen.queryByRole('status')).toBeNull();
});
