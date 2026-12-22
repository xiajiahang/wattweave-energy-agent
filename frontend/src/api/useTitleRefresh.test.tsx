import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { getThreads } from './client';
import { useTitleRefresh } from './useTitleRefresh';
vi.mock('./client', () => ({ getThreads: vi.fn() }));
afterEach(() => { vi.useRealTimers(); });
it('refreshes on admission and stops after the background title completes', async () => {
  vi.useFakeTimers();
  vi.mocked(getThreads).mockResolvedValueOnce([{threadId:'t', plantId:'p', createdAt:'', titleStatus:'generating'}])
    .mockResolvedValue([{threadId:'t', plantId:'p', createdAt:'', titleStatus:'done'}]);
  const refresh = vi.fn();
  const {result, unmount} = renderHook(() => useTitleRefresh('t', refresh));
  await act(async () => { result.current(); });
  expect(refresh).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  expect(refresh).toHaveBeenCalledTimes(2);
  await act(async () => { await vi.advanceTimersByTimeAsync(45000); });
  expect(refresh).toHaveBeenCalledTimes(2);
  unmount();
});
it('stops polling at the deadline even when the title never finishes', async () => {
  vi.useFakeTimers();
  vi.mocked(getThreads).mockClear().mockResolvedValue([
    {threadId:'t', plantId:'p', createdAt:'', titleStatus:'generating'},
  ]);
  const refresh = vi.fn();
  const {result, unmount} = renderHook(() => useTitleRefresh('t', refresh));
  await act(async () => { result.current(); });
  await act(async () => { await vi.advanceTimersByTimeAsync(45000); });
  const reads = vi.mocked(getThreads).mock.calls.length;
  await act(async () => { await vi.advanceTimersByTimeAsync(60000); });
  expect(getThreads).toHaveBeenCalledTimes(reads);
  unmount();
});
it('does not schedule a new poll when an old request resolves after unmount', async () => {
  vi.useFakeTimers();
  let resolve!: (rows: Awaited<ReturnType<typeof getThreads>>) => void;
  vi.mocked(getThreads).mockClear().mockImplementation(() => new Promise(done => { resolve = done; }));
  const refresh = vi.fn();
  const {result, unmount} = renderHook(() => useTitleRefresh('t', refresh));
  act(() => { result.current(); });
  unmount();
  await act(async () => {
    resolve([{threadId:'t', plantId:'p', createdAt:'', titleStatus:'generating'}]);
    await vi.advanceTimersByTimeAsync(45000);
  });
  expect(refresh).toHaveBeenCalledTimes(1);
  expect(getThreads).toHaveBeenCalledTimes(1);
});
