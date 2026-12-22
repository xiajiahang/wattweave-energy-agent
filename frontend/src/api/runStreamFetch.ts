/** Require a terminal event on run SSE streams, including clean but premature EOF. */
export async function runStreamFetch(
  input: RequestInfo | URL, init?: RequestInit
): Promise<Response> {
  const response = await fetch(input, init);
  const url = input instanceof Request ? input.url : String(input);
  if (!url.includes('/runs/stream') || !response.ok || !response.body
      || !response.headers.get('content-type')?.includes('text/event-stream')) return response;
  const decoder = new TextDecoder();
  let pending = '';
  let terminal = false;
  let eventName = '';
  let hasData = false;
  const inspect = (text: string) => {
    pending += text;
    const lines = pending.split('\n');
    pending = lines.pop() ?? '';
    for (const line of lines) {
      const field = line.replace(/\r$/, '');
      if (field.startsWith('event:')) eventName = field.slice(6).trim();
      if (field.startsWith('data:')) hasData = true;
      if (!field) {
        terminal ||= hasData && (eventName === 'end' || eventName === 'error');
        eventName = '';
        hasData = false;
      }
    }
  };
  const body = response.body.pipeThrough(new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      inspect(decoder.decode(chunk, {stream: true}));
      controller.enqueue(chunk);
    },
    flush() {
      inspect(decoder.decode());
      if (!terminal) throw new Error('Run stream ended before its terminal event.');
    },
  }));
  return new Response(body, {status: response.status, statusText: response.statusText,
    headers: response.headers});
}
