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
