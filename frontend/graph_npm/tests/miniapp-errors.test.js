import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const source = readFileSync(new URL('../main.js', import.meta.url), 'utf8');

test('parent profile submission checks for duplicates before writing', async () => {
    const start = source.indexOf("const url = new URL(api_url + '/api/profile');");
    const end = source.indexOf('if (api_response.data.length)', start);
    assert.ok(start >= 0 && end > start);

    const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
    const runCheck = new AsyncFunction(
        'api_url', 'auth_data', 'first_name', 'api_request', 'window',
        'profile_error_target', 'graph_container',
        source.slice(start, end) + 'return true;',
    );
    const failures = [];
    const check = response => runCheck(
        'https://example.test', {}, 'Profile', async () => response,
        {showMiniAppError: (_, options) => failures.push(options)},
        {}, {style: {}},
    );
    assert.equal(await check({ok: false, errorType: 'network'}), undefined);
    assert.equal(await check({ok: true, data: null}), undefined);
    assert.equal(await check({ok: true, data: []}), true);
    assert.deepEqual(failures.map(({error, retry}) => [error.errorType, retry]), [
        ['network', undefined], ['processing', undefined],
    ]);

    const submit = source.slice(start, source.indexOf('this.disabled = false;', end));
    assert.match(submit, /\/api\/profile\//);
    assert.doesNotMatch(submit, /\bretry\s*:/);
    assert.match(submit, /finally\s*\{/);
});

test('service refresh reports a background failure without clearing graph data', () => {
    const start = source.indexOf('async function refresh_service_graph()');
    const end = source.indexOf('\n    }', start);
    assert.ok(start >= 0 && end > start);
    const refresh = source.slice(start, end);
    assert.match(refresh, /await service_reader\.refresh\(\)/);
    assert.match(refresh, /if \(service_graph_ready\)[\s\S]*background: true/);
    assert.doesNotMatch(refresh, /clear_service_graph\(/);
});
