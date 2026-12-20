const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(require.resolve('./code.js'), 'utf8');
const marks = source.match(/^([ \t]*)function appendMeetupMarks\([^\n]*\n[\s\S]*?^\1\}/m)[0];
const outcome = source.match(/^([ \t]*)function mapWriteOutcomeUncertain\([^\n]*\n[\s\S]*?^\1\}/m)[0];

function renderMark(write, read) {
  let panel;
  const appendMeetupMarks = vm.runInNewContext(outcome + '\n' + marks + '\nappendMeetupMarks', {
    document: {
      createElement() {
        return {
          attributes: {},
          setAttribute(name, value) { this.attributes[name] = value; },
          addEventListener(name, handler) { this[name] = handler; },
        };
      },
    },
    window: {
      showMiniAppError(target, options) { panel = options; },
      clearMiniAppError() { panel = undefined; },
    },
  });
  const children = [];
  appendMeetupMarks({ appendChild: child => children.push(child) }, { meet: false }, [['meet', 'Встретиться']], write, read);
  return { button: children[0], error: () => panel };
}

test('uncertain mark writes require a successful read before the next write', async () => {
  const writes = [];
  let reads = 0;
  const { button, error } = renderMark(async (field, value) => {
    writes.push([field, value]);
    return writes.length === 1 ? { ok: false, status: 503 } : { ok: true, data: { meet: false } };
  }, async () => {
    reads += 1;
    return reads === 1 ? { ok: false, status: 503 } : { ok: true, data: { meet: true } };
  });

  await button.click();
  assert.equal(button.disabled, true);
  assert.equal(typeof error().retry, 'function');

  await assert.rejects(error().retry(), error => error.status === 503);
  assert.equal(button.disabled, true);
  assert.deepEqual(writes, [['meet', true]]);

  await error().retry();
  assert.equal(button.disabled, false);
  assert.equal(button.attributes['aria-pressed'], 'true');
  assert.deepEqual(writes, [['meet', true]]);

  await button.click();
  assert.deepEqual(writes, [['meet', true], ['meet', false]]);
});

test('a definitive mark rejection allows a new explicit attempt without a read', async () => {
  let writes = 0;
  const { button, error } = renderMark(async () => {
    writes += 1;
    return { ok: false, status: 403 };
  }, () => assert.fail('a definitive rejection does not need reconciliation'));

  await button.click();
  assert.equal(button.disabled, false);
  assert.equal(error().retry, undefined);
  await button.click();
  assert.equal(writes, 2);
});

test('uncertain event creation blocks another POST until a verified reload', async () => {
  const picker = source.match(/^([ \t]*)function openMeetupPointPicker\([^\n]*\n[\s\S]*?^\1\}/m)[0];
  const pendingWrites = source.match(/var uncertainMeetupWrites = new Set\(\);/)[0];
  const state = { auth: { auth_token: 'fixture' }, mapPointPicker: null };
  const failure = { ok: false, status: 503 };
  let posts = 0;
  let reads = 0;
  let check;
  let message;
  const open = vm.runInNewContext([outcome, pendingWrites, picker, 'openMeetupPointPicker'].join('\n'), {
    state,
    eveningActive: true,
    eveningSelection: 1,
    eveningChatId: 'group',
    groupMapParams: () => ({ chat_id: 'group' }),
    openMapPointPicker(options) { state.mapPointPicker = options; },
    async serviceAuthRequest(path, request) {
      assert.equal(path, '/api/group/evening/meetups/');
      assert.equal(request.method, 'POST');
      posts += 1;
      return failure;
    },
    setMapError(title, error, retry) { check = retry; },
    setMapStatus(value) { message = value; },
    async reloadMeetupSelection() { return ++reads === 2; },
  });

  open();
  const draft = state.mapPointPicker;
  const point = { latitude: 52.52, longitude: 13.41 };
  await assert.rejects(draft.write(false, point), error => error === failure);
  assert.equal(state.mapPointPicker, draft);
  await assert.rejects(draft.write(false, point), error => error === failure);
  assert.equal(posts, 1);

  state.mapPointPicker = null;
  open();
  assert.equal(state.mapPointPicker, null);
  assert.equal(typeof check, 'function');
  await check();
  open();
  assert.equal(state.mapPointPicker, null);
  await check();
  assert.equal(reads, 2);
  assert.equal(posts, 1);
  assert.match(message, /Проверьте список ивентов/);

  open();
  assert.ok(state.mapPointPicker);
  assert.equal(posts, 1);
});
