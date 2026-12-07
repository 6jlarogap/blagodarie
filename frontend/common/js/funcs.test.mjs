import assert from 'node:assert/strict';
import { readFile, readdir } from 'node:fs/promises';
import vm from 'node:vm';

const source = await readFile(new URL('./funcs.js', import.meta.url), 'utf8');
const popupCss = await readFile(new URL('../css/funcs.css', import.meta.url), 'utf8');

async function authRequest(host) {
  const requests = [];
  const storage = { getItem: () => null, setItem: () => {} };
  const location = new URL(`https://${host}/?mini_app=1`);
  const window = {
    location,
    DOVERABOT_API_URL: 'https://api.doverabot.ru',
    Telegram: { WebApp: { initData: 'signed-init-data' } },
    localStorage: storage,
    sessionStorage: storage,
    history: { replaceState: () => {} },
  };
  const context = {
    window,
    document: {
      cookie: '',
      title: '',
      head: {},
      createElement: () => ({}),
      addEventListener: () => {},
    },
    URL,
    URLSearchParams,
    fetch: async (url) => {
      requests.push(String(url));
      return { ok: true, status: 200, json: async () => ({ auth_token: 'token' }) };
    },
  };

  vm.runInNewContext(source, context);
  assert.equal((await window.check_auth()).auth_token, 'token');
  return requests;
}

async function authFailure(message, expected, options = {}) {
  const storage = { getItem: () => null, setItem: () => {} };
  const window = {
    location: new URL(options.url || 'https://2.27.167.172/?mini_app=1'),
    Telegram: { WebApp: {
      initData: 'signed-init-data',
      initDataUnsafe: { user: { id: 7000000421 }, start_param: options.startParam },
    } },
    localStorage: storage,
    sessionStorage: storage,
    history: { replaceState() {} },
  };
  const document = { cookie: '', title: '', head: {}, createElement: () => ({}), addEventListener() {}, getElementById: () => null };
  if (options.script) document.currentScript = { src: options.script };
  const timestamp = '2026-12-07T10:11:12.345Z';
  class FixedDate extends Date {
    static now() { return Date.parse(timestamp); }
  }
  const response = new Response(options.body === undefined ? JSON.stringify({ message }) : options.body, {
    status: 400,
    headers: options.headers || { 'Content-Type': 'application/json' },
  });
  let fetchCount = 0;
  vm.runInNewContext(source, {
    window, document, URL, URLSearchParams, Date: FixedDate,
    fetch: async () => {
      fetchCount++;
      return response;
    },
  });
  assert.equal(await window.check_auth(), null);
  assert.equal(window.telegram_web_app_auth_error, expected);
  assert.equal(fetchCount, 1);
  assert.equal(response.bodyUsed, true);
  const diagnostic = window.get_telegram_auth_diagnostics();
  assert.ok(diagnostic.includes('Время UTC: ' + timestamp));
  assert.ok(diagnostic.includes('HTTP: 400'));
  assert.ok(diagnostic.includes('Content-Type: ' + (options.mime || 'application/json')));
  assert.ok(diagnostic.includes('Тело HTTP 400: ' + (options.kind ||
    (expected === 'auth_http_400' ? 'json-other-message' : 'json-known-message'))));
  assert.ok(diagnostic.includes('Запуск: ' + (options.launch || 'неизвестно')));
  assert.ok(diagnostic.includes('Релиз: ' + (options.release || 'неизвестно')));
  for (const sentinel of ['signed-init-data', '7000000421', 'raw-server-token', '7712345', 'private-query', 'private-hash']) {
    assert.ok(!diagnostic.includes(sentinel));
  }
}

for (const [message, code] of [
  ['Неверный запрос', 'auth_invalid'],
  ['Неверный запрос, данные не прошли проверку на hash', 'auth_hash_invalid'],
  ['Неверный запрос, данные авторизации устарели', 'auth_expired'],
  ['В системе не определен TELEGRAM_BOT_TOKEN', 'auth_configuration'],
  ['unrecognized server error', 'auth_http_400'],
]) await authFailure(message, code);

await authFailure('raw-server-token', 'auth_http_400', {
  url: 'https://doverabot.ru/offer/?participant_map=1&evening_event=7712345&mini_app=1&x=private-query#private-hash',
  startParam: 'e_7712345',
  script: 'https://doverabot.ru/common/js/funcs.js?v=128e98067e81&x=private-query',
  release: '128e98067e81',
  launch: 'ссылка на ивент',
  headers: { 'Content-Type': 'Application/JSON; charset=utf-8' },
});
for (const [query, launch] of [
  ['participant_map=1&mini_app=1&evening_event=7712345', 'ссылка на ивент'],
  ['group_card=1&mini_app=1', 'группа'],
  ['participant_map=1&mini_app=1', 'личная карта'],
]) await authFailure('raw-server-token', 'auth_http_400', {
  url: 'https://doverabot.ru/offer/?' + query,
  launch,
  script: 'https://doverabot.ru/common/js/funcs.js?v=raw-server-token',
});
for (const [body, headers, mime, kind] of [
  ['[]', { 'Content-Type': 'application/problem+json' }, 'application/problem+json', 'json-other-shape'],
  ['', {}, 'text/plain', 'empty'],
  ['<!doctype html><p>raw-server-token</p>', { 'Content-Type': 'text/html' }, 'text/html', 'html'],
  ['raw-server-token', { 'Content-Type': 'application/raw-server-token' }, 'other', 'invalid-or-non-json'],
  [new Uint8Array([33]), {}, 'нет', 'invalid-or-non-json'],
]) await authFailure(null, 'auth_http_400', { body, headers, mime, kind });

for (const [host, expected] of [
  ['doverabot.ru', 'https://doverabot.ru/auth/telegram/'],
  ['map.doverabot.ru', 'https://map.doverabot.ru/auth/telegram/'],
  ['2.27.167.172', 'https://2.27.167.172/api/auth/telegram/'],
  ['d3.doverabot.ru', 'https://api.doverabot.ru/api/auth/telegram/'],
]) {
  assert.deepEqual(await authRequest(host), [expected]);
}

async function authStages(withToken = false) {
  let script, finishResponse, finishBody, finishRedemption;
  const storage = { getItem: () => null, setItem: () => {} };
  const window = { location: new URL('https://doverabot.ru/offer/?mini_app=1' + (withToken ? '&authdata_token=fake' : '')),
    localStorage: storage, sessionStorage: storage, history: { replaceState() {} } };
  const document = { cookie: '', title: '', head: { appendChild: value => { script = value; } },
    createElement: () => ({}), addEventListener() {}, getElementById: () => null };
  vm.runInNewContext(source, { window, document, URL, URLSearchParams, fetch: url =>
    new Promise(resolve => { if (String(url).includes('/api/token/')) finishRedemption = resolve; else finishResponse = resolve; }) });
  const auth = window.check_auth();
  assert.equal(window.get_telegram_auth_stage(), withToken ? 'redeem' : 'sdk');
  window.Telegram = { WebApp: { initData: 'fake' } };
  script.onload();
  await Promise.resolve();
  assert.equal(window.get_telegram_auth_stage(), withToken ? 'redeem' : 'request');
  const snapshot = window.get_telegram_auth_diagnostics();
  assert.match(snapshot, /Запрос: ожидает ответ/);
  assert.match(snapshot, /HTTP: нет\nContent-Type: нет\nТело HTTP 400: нет/);
  assert.match(snapshot, /https:\/\/doverabot.ru\/auth\/telegram\//);
  assert.ok(!snapshot.includes('fake'));
  finishResponse({ ok: true, json: () => new Promise(resolve => { finishBody = resolve; }) });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(window.get_telegram_auth_stage(), withToken ? 'redeem' : 'body');
  if (withToken) {
    finishRedemption({ ok: false });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(window.get_telegram_auth_stage(), 'body');
  }
  finishBody({ auth_token: 'fake' });
  assert.equal((await auth).auth_token, 'fake');
}
await authStages();
await authStages(true);

for (const fragment of [
  '@media (max-width: 600px), (pointer: coarse)',
  'font-size: clamp(18px, 4.5vw, 20px)',
  'font-size: clamp(20px, 5vw, 24px)',
  'padding: clamp(12px, 4vw, 20px)',
  'min-height: 48px',
  'input[type="button"]',
  'tr:has(> td > .sympa) > td',
  'justify-content: center',
  'border: 1px solid currentColor',
  'background: ButtonFace',
  'width: 100% !important',
  'width: 52px',
  'height: 52px',
  '100dvh',
  'overflow: auto',
  '.leaflet-popup-content',
  '.leaflet-popup-close-button',
]) assert.ok(popupCss.includes(fragment), `missing popup CSS: ${fragment}`);

assert.match(
  popupCss,
  /\.leaflet-container \.leaflet-popup-content tr:has\(> td > \.sympa\) > td \{[\s\S]*?display: block;[\s\S]*?width: 100%;/,
  'only the Meetgame action row must stack full-width on mobile',
);
assert.match(
  popupCss,
  /\.leaflet-container \.leaflet-popup-content tr:first-child > td:nth-child\(2\) > a \{[\s\S]*?width: 100%;[\s\S]*?border: 1px solid currentColor;[\s\S]*?background: ButtonFace;/,
  'ordinary popup action links must be full-width buttons without affecting detail rows',
);
assert.match(
  popupCss,
  /\.leaflet-container \.leaflet-popup-content input\[type="button"\] \{[\s\S]*?justify-content: center;[\s\S]*?width: 100%;/,
  'Meetgame action controls must fill and center in their stacked rows',
);

const cssHref = '/css/funcs.cfeff327ed20d9fb.css?v=20260830T151400Z';
for (const file of [
  '../../graph_npm/index.html',
  '../../graph_npm/dist/index.html',
  '../../map_npm/dist/index.html',
  '../../mgraph/dist/index.html',
]) {
  const html = await readFile(new URL(file, import.meta.url), 'utf8');
  assert.ok(html.includes(cssHref), `missing cache-busted CSS in ${file}`);
  if (file.includes('map_npm')) {
    assert.ok(html.includes('content="width=device-width, initial-scale=1"'));
    assert.ok(!html.includes('user-scalable'));
  }
}

function classSpecificity(selector) {
  return (selector.match(/\.[\w-]+|\[[^\]]+\]|:(?!:)[\w-]+/g) || []).length;
}

const mapAssets = new URL('../../map_npm/dist/assets/', import.meta.url);
const leafletCss = await readFile(new URL(
  (await readdir(mapAssets)).find((file) => file.endsWith('.css')),
  mapAssets,
), 'utf8');
for (const [shared, bundled] of [
  ['.leaflet-container .leaflet-popup-content', '.leaflet-popup-content'],
  ['.leaflet-container .leaflet-popup a.leaflet-popup-close-button', '.leaflet-container a.leaflet-popup-close-button'],
]) {
  assert.ok(leafletCss.includes(bundled), `bundled Leaflet selector changed: ${bundled}`);
  assert.ok(popupCss.includes(shared), `missing effective Leaflet override: ${shared}`);
  assert.ok(classSpecificity(shared) > classSpecificity(bundled), `Leaflet override loses cascade: ${shared}`);
}
