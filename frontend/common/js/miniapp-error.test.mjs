import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('./funcs.js', import.meta.url), 'utf8');

function runtime(fetch, clipboard) {
  const document = { createElement: (tag) => new Element(tag), addEventListener() {} };
  const window = { location: new URL('https://example.test/') };
  vm.runInNewContext(source, { window, document, fetch, URL, URLSearchParams, navigator: { clipboard } });
  return { window, document };
}

class Element {
  children = [];
  attributes = new Map();
  listeners = new Map();
  style = {};
  textContent = '';

  constructor(tag) {
    this.tag = tag;
  }

  append(...children) {
    for (const child of children) child.parentNode = this;
    this.children.push(...children);
  }

  remove() {
    this.parentNode.children = this.parentNode.children.filter((child) => child !== this);
    this.parentNode = null;
  }

  setAttribute(name, value) { this.attributes.set(name, value); }
  getAttribute(name) { return this.attributes.get(name); }
  removeAttribute(name) { this.attributes.delete(name); }
  addEventListener(name, listener) { this.listeners.set(name, listener); }
}

test('api_request classifies failures while retaining the legacy response fields', async () => {
  const options = { headers: { 'content-type': 'application/json' } };
  const inbound = [
    () => new Response('{"ok":true}', options),
    () => new Response('{"message":"failure"}', { ...options, status: 503 }),
    () => new Response('{', options),
    () => ({ headers: new Headers(), text: async () => { throw new Error('read'); } }),
    () => { throw new TypeError('fetch'); },
    () => { throw new DOMException('abort', 'AbortError'); },
  ];
  const { window } = runtime(() => inbound.shift()());
  const results = [];
  while (inbound.length) results.push(await window.api_request('/api'));
  assert.deepEqual(results.map(({ ok, status, errorType }) => [ok, status, errorType]), [
    [true, 200, undefined], [false, 503, 'http'], [false, 0, 'parse'],
    [false, 0, 'processing'], [false, 0, 'network'], [false, 0, 'abort'],
  ]);
  assert.equal(results[1].data.message, 'failure');
  assert.equal(results[2].httpStatus, 200);
  assert.equal(results[4].data.message, 'fetch');
});

test('Mini App errors preserve surrounding content and copy only safe diagnostics', async () => {
  let copied;
  let attempts = 0;
  let finish;
  const { window, document } = runtime(undefined, {
    async writeText(text) {
      copied = text;
      throw new Error('denied');
    },
  });
  const target = document.createElement('div');
  const existing = document.createElement('input');
  target.append(existing);
  const options = {
    title: 'Не удалось загрузить',
    operation: 'Загрузка профиля',
    error: { errorType: 'http', status: 503, data: 'secret' },
    retry() {
      attempts++;
      return new Promise((resolve) => { finish = resolve; });
    },
  };
  window.showMiniAppError(target, options);
  const panel = target.children[1];
  const [, retry, details] = panel.children;
  const [, text, copy, status] = details.children;
  window.showMiniAppError(target, options);
  window.showMiniAppError(target, { ...options, error: { name: 'AbortError' } });
  assert.deepEqual(target.children, [existing, panel]);
  const running = retry.listeners.get('click')();
  await retry.listeners.get('click')();
  assert.equal(attempts, 1);
  finish();
  await running;
  await copy.listeners.get('click')();
  assert.equal(text.textContent, 'Загрузка профиля\nОшибка сервера (HTTP 503)');
  assert.equal(copied, text.textContent);
  assert.match(status.textContent, /вручную/);
  window.showMiniAppError(target, { ...options, background: true });
  assert.equal(target.children[1].children.length, 1);
  window.clearMiniAppError(target);
  assert.deepEqual(target.children, [existing]);
});
