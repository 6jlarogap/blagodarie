const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('frontend/common/js/funcs.js', 'utf8');
const html = fs.readFileSync('frontend/rent_map/index.html', 'utf8');
const earlyScript = html.match(/<body>\s*<script>([\s\S]*?)<\/script>/)[1];

function initialClasses(search) {
  const classes = [];
  vm.runInNewContext(earlyScript, { URLSearchParams, window: { location: { search } },
    document: { body: { classList: { add: (...names) => classes.push(...names) } } } });
  return classes;
}

async function launch(href, start) {
  const location = new URL(href);
  let redirected = '';
  location.replace = (url) => { redirected = url; };
  const requests = [];
  const storage = { getItem: () => null, setItem: () => {} };
  const window = { location, Telegram: { WebApp: { initData: 'signed', initDataUnsafe: { start_param: start } } },
    localStorage: storage, sessionStorage: storage, history: { replaceState() {} } };
  const document = { cookie: '', title: '', head: {}, createElement: () => ({}), addEventListener() {}, getElementById: () => null };
  vm.runInNewContext(source, { window, document, URL, URLSearchParams, fetch: async (url) => {
    requests.push(String(url));
    return { ok: true, status: 200, json: async () => ({ auth_token: 'token' }) };
  } });
  const auth = await window.check_auth();
  return { redirected, requests, auth };
}

(async () => {
  assert.deepEqual(initialClasses('?chat_id=-123'), ['service-mode', 'group-map-mode']);
  assert.deepEqual(initialClasses(''), []);
  assert.deepEqual(initialClasses('?chat_id=invalid'), []);
  const initial = await launch('https://doverabot.ru/?mini_app=1#tgWebAppData=opaque', 'm_-123');
  assert.equal(initial.redirected, 'https://doverabot.ru/offer/?chat_id=-123&mini_app=1#tgWebAppData=opaque');
  assert.equal(initial.requests.length, 0);
  const target = await launch(initial.redirected, 'm_-123');
  assert.equal(target.redirected, '');
  assert.deepEqual(target.requests, ['https://doverabot.ru/auth/telegram/']);
  assert.equal(target.auth.auth_token, 'token');
  const graph = await launch('https://doverabot.ru/?mini_app=1#tgWebAppData=opaque', 'g_-123');
  assert.equal(graph.redirected, 'https://doverabot.ru/graph/?tgr=-123&mini_app=1#tgWebAppData=opaque');
  assert.equal((await launch(graph.redirected, 'g_-123')).redirected, '');
  assert.equal((await launch('https://map.doverabot.ru/offer/?chat_id=-123&mini_app=1#tgWebAppData=opaque', 'm_-123')).redirected, initial.redirected);
  assert.equal((await launch('https://d3.doverabot.ru/?mini_app=1#tgWebAppData=opaque', 'g_-123')).redirected, graph.redirected);
  const ipMap = await launch('https://2.27.167.172/?mini_app=1#tgWebAppData=opaque', 'm_-123');
  assert.equal(ipMap.redirected, 'https://2.27.167.172/offer/?chat_id=-123&mini_app=1#tgWebAppData=opaque');
  const ipTarget = await launch(ipMap.redirected, 'm_-123');
  assert.equal(ipTarget.redirected, '');
  const ipGraph = await launch('https://2.27.167.172/?mini_app=1', 'g_-123');
  assert.equal(ipGraph.redirected, 'https://2.27.167.172/graph/?tgr=-123&mini_app=1');
  assert.equal((await launch(ipGraph.redirected, 'g_-123')).redirected, '');
  process.stdout.write('group map routing checks passed\n');
})().catch(error => { process.stderr.write(error.stack + '\n'); process.exitCode = 1; });
