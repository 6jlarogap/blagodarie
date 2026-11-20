import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const source = await readFile(new URL('./funcs.js', import.meta.url), 'utf8');
function api(fetch) {
  const window = { location: new URL('https://example.test/') };
  vm.runInNewContext(source, {
    window, document: { addEventListener() {} }, fetch, URL, URLSearchParams,
    TextDecoder, TextEncoder, FormData,
  });
  return window.api_request;
}
const encoder = new TextEncoder();
function response(chunks, options = {}) {
  let index = 0;
  const body = new ReadableStream({
    async pull(controller) {
      if (options.gate && index === 1) await options.gate;
      if (index < chunks.length) controller.enqueue(chunks[index++]);
      else controller.close();
    },
    cancel() { options.cancelled?.(); },
  });
  return new Response(body, { status: options.status || 200,
    headers: { 'content-type': options.contentType || 'application/json' } });
}
const jsonChunks = (text) => [...encoder.encode(text)].map((byte) => Uint8Array.of(byte));

// UTF-8 split at every byte, escaped text, nested `nodes` properties, and metadata after nodes.
{
  const text = JSON.stringify({ meta: { nodes: ['ignore'] }, nodes: [{ name: 'Тест "x"', nested: { nodes: [1] } }, { id: 2 }], tail: true });
  const batches = []; let complete = 0;
  const result = await api(async () => response(jsonChunks(text)))('https://example.test/graph', {
    onGraphNodes: async (batch) => batches.push(batch), onGraphNodesComplete: async () => complete++,
  });
  assert.equal(result.ok, true, JSON.stringify(result));
  assert.deepEqual(JSON.parse(JSON.stringify(result.data.nodes)), [{ name: 'Тест "x"', nested: { nodes: [1] } }, { id: 2 }]);
  assert.deepEqual(JSON.parse(JSON.stringify(batches.flat())), JSON.parse(JSON.stringify(result.data.nodes)));
  assert.equal(complete, 1);
}

// A complete node in the first chunk arrives before the second chunk is released.
{
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  let sent = false; const emittedCounts = [];
  const apiRequest = api(async () => {
    let pull = 0;
    return new Response(new ReadableStream({ async pull(controller) {
      if (!pull++) controller.enqueue(encoder.encode('{"nodes":[{"id":1},'));
      else { await gate; controller.enqueue(encoder.encode('{"id":2}],"meta":1}')); controller.close(); }
    } }), { headers: { 'content-type': 'application/json' } });
  });
  const pending = apiRequest('https://example.test/graph', { onGraphNodes: async (batch) => { emittedCounts.push(batch.length); } });
  await new Promise((resolve) => setTimeout(resolve, 0));
  sent = emittedCounts.length > 0;
  release();
  assert.equal(sent, true);
  const gatedResult = await pending;
  assert.equal(gatedResult.ok, true, JSON.stringify(gatedResult));
  assert.deepEqual(emittedCounts, [1, 1]);
}

// Empty arrays, malformed/truncated data, duplicate top-level keys, and denied responses.
for (const [text, ok] of [['{"nodes":[]}', true], ['{"nodes":[{"id":1}]} trailing', false], ['{"nodes":[{"id":1}', false], ['{"nodes":[],"nodes":[]}', false]]) {
  let calls = 0;
  const result = await api(async () => response([encoder.encode(text)]))('https://example.test/graph', {
    onGraphNodes: async () => calls++, onGraphNodesComplete: async () => {},
  });
  assert.equal(result.ok, ok, text);
  if (!ok) assert.equal(result.status, 0);
  if (text === '{"nodes":[]}') assert.equal(calls, 0);
}
{
  let calls = 0;
  const result = await api(async () => response([encoder.encode('[{"nodes":[{"id":1}]}]')]))('https://example.test/graph', {
    onGraphNodes: async () => calls++, onGraphNodesComplete: async () => calls++,
  });
  assert.equal(result.ok, true);
  assert.equal(Array.isArray(result.data), true);
  assert.equal(calls, 0);
}
{
  let calls = 0;
  const result = await api(async () => response(jsonChunks('{"nodes":[{"id":1}]}'), { status: 403 }))('https://example.test/graph', {
    onGraphNodes: async () => calls++, onGraphNodesComplete: async () => calls++,
  });
  assert.equal(result.status, 403);
  assert.equal(calls, 0);
}
{
  let calls = 0;
  const result = await api(async () => response([encoder.encode('{"nodes":[{"id":1}]}')], { contentType: 'text/plain' }))('https://example.test/graph', {
    onGraphNodes: async () => calls++, onGraphNodesComplete: async () => calls++,
  });
  assert.equal(result.ok, true);
  assert.equal(result.data, '{"nodes":[{"id":1}]}');
  assert.equal(calls, 0);
}

// Callback rejection cancels the reader; abort during backpressure prevents later callbacks.
{
  let cancelled = false;
  const result = await api(async () => response(jsonChunks('{"nodes":[{"id":1}]}'), { cancelled: () => cancelled = true }))('https://example.test/graph', {
    onGraphNodes: async () => { throw new Error('callback failed'); },
  });
  assert.equal(result.status, 0);
  assert.equal(cancelled, true);
}
{
  const controller = new AbortController(); let finishCallback; let complete = 0;
  const gate = new Promise((resolve) => { finishCallback = resolve; });
  const text = '{"nodes":[' + Array.from({ length: 100 }, (_, i) => `{"id":${i}}`).join(',') + '],"tail":1}';
  const pending = api(async (_url, init) => {
    assert.equal(init.signal, controller.signal);
    return response([encoder.encode(text)]);
  })('https://example.test/graph', {
    signal: controller.signal,
    onGraphNodes: async () => { await gate; }, onGraphNodesComplete: async () => complete++,
  });
  await new Promise((resolve) => setTimeout(resolve, 0));
  controller.abort(); finishCallback();
  const result = await pending;
  assert.equal(result.status, 0);
  assert.equal(complete, 0);
}
{
  const controller = new AbortController(); let complete = 0, batches = 0;
  const result = await api(async () => response([encoder.encode('{"nodes":[{"id":1}],"tail":1}')]))('https://example.test/graph', {
    signal: controller.signal,
    onGraphNodes: async () => batches++,
    onGraphNodesComplete: async () => { complete++; controller.abort(); },
  });
  assert.equal(result.status, 0);
  assert.equal(batches, 1);
  assert.equal(complete, 1);
}
{
  const controller = new AbortController(); let calls = 0;
  const result = await api(async () => response([encoder.encode('{"nodes":[{"id":1}]}')]))('https://example.test/graph', {
    signal: controller.signal,
    onProgress: ({ received }) => { if (received) controller.abort(); },
    onGraphNodes: async () => calls++, onGraphNodesComplete: async () => calls++,
  });
  assert.equal(result.status, 0);
  assert.equal(calls, 0);
}

// response.text fallback and the unchanged legacy result shape.
{
  let calls = 0;
  const result = await api(async () => ({ ok: true, status: 200,
    headers: new Headers({ 'content-type': 'application/json' }), text: async () => '{"nodes":[{"id":7}]}',
  }))('https://example.test/graph', { onGraphNodes: async (batch) => calls += batch.length });
  assert.equal(result.ok, true);
  assert.equal(calls, 1);
  const legacy = await api(async () => response([encoder.encode('{"ok":1}')]))('https://example.test/legacy');
  assert.deepEqual(JSON.parse(JSON.stringify(legacy)), { ok: true, status: 200, data: { ok: 1 } });
}

console.log('graph stream tests passed');
