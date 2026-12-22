import { afterEach, expect, it, vi } from 'vitest';
import { runStreamFetch } from './runStreamFetch';

afterEach(() => vi.unstubAllGlobals());

it.each(['end', 'error'])('accepts a %s event without changing the response', async terminal => {
  const wire = `event: messages\ndata: 你好\n\nevent: ${terminal}\ndata: {}\n\n`;
  const bytes = new TextEncoder().encode(wire);
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
      controller.close();
    },
  }), {headers: {'content-type': 'text/event-stream'}})));
  expect(await (await runStreamFetch('/threads/t/runs/stream')).text()).toBe(wire);
});

it('rejects silent EOF after partial output', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('event: messages\ndata: partial\n\n',
    {headers: {'content-type': 'text/event-stream'}})));
  await expect((await runStreamFetch('/threads/t/runs/stream')).text()).rejects.toThrow('terminal event');
});

it('leaves admission errors and other endpoints unchanged', async () => {
  const response = new Response('private', {status: 429});
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response));
  expect(await runStreamFetch('/threads/t/runs/stream')).toBe(response);
});
