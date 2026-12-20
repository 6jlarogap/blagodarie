const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

function loadFunction(file, name, globals) {
    const source = readFileSync(require('node:path').join(__dirname, file), 'utf8');
    const declaration = source.match(new RegExp(
        '^([ ]*)async function ' + name + '\\(\\) \\{[\\s\\S]*?^\\1\\}', 'm'
    ));
    assert.ok(declaration, name);
    return vm.runInNewContext('(' + declaration[0] + ')', globals);
}

test('rental loading keeps existing results when an API request fails and retries the read', async () => {
    const target = {};
    const error = { ok: false, errorType: 'network' };
    const state = { offers: [{ uuid: 'existing' }] };
    const shown = [];
    const cleared = [];
    const renders = [];
    let response = error;
    const empty = { ok: true, data: {} };
    const loadRentals = loadFunction('code.js', 'loadRentals', {
        state,
        MOSCOW: [55, 37],
        setLoading() {},
        setMessage() {},
        setMapStatus() {},
        mapLoadErrorTarget: () => target,
        updateUrlState() {},
        searchParams() {},
        pointParams() {},
        apiGet: path => path.includes('/search/') ? response : empty,
        ensureSelectedOffer: offers => offers,
        renderListings: offers => renders.push(offers),
        renderMap() {},
        window: {
            showMiniAppError: (...args) => shown.push(args),
            clearMiniAppError: target => cleared.push(target)
        }
    });

    await loadRentals();
    assert.equal(state.offers[0].uuid, 'existing');
    assert.equal(renders.length, 0);
    assert.equal(shown[0][0], target);
    assert.equal(shown[0][1].error, error);
    response = empty;
    await shown[0][1].retry();
    assert.equal(renders.length, 1);
    assert.deepEqual(cleared, [target]);
});

test('dating lobby errors reuse one target and switch to compact polling feedback after success', async () => {
    const shown = [];
    const cleared = [];
    const status = { after(target) { this.nextElementSibling = target; } };
    const error = new Error('offline');
    const globals = {
        status,
        state: undefined,
        active: true,
        mutationCount: 0,
        requestVersion: 0,
        trustArrows: false,
        api: async () => { throw error; },
        applyState: next => { globals.state = next; },
        document: {
            createElement: () => ({
                classList: { contains(name) { return name === status.nextElementSibling.className; } }
            })
        },
        window: {
            showMiniAppError: (...args) => shown.push(args),
            clearMiniAppError: target => cleared.push(target)
        }
    };
    const refresh = loadFunction('dating-game.js', 'refresh', globals);

    await refresh();
    await refresh();
    assert.equal(shown[0][0], shown[1][0]);
    assert.equal(shown[0][1].title, 'Не удалось загрузить лобби');
    assert.equal(shown[0][1].background, false);
    globals.api = async () => ({ joined: false });
    await shown[0][1].retry();
    assert.deepEqual(cleared, [status.nextElementSibling]);
    globals.api = async () => { throw error; };
    await refresh();
    assert.equal(shown[2][0], status.nextElementSibling);
    assert.equal(shown[2][1].background, true);
    assert.equal(shown[2][1].retry, undefined);
});
