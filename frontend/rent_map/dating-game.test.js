const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, 'dating-game.js'), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));

class Node {
    constructor(tag, text = '') {
        this.tagName = tag;
        this.children = [];
        this.listeners = {};
        this.textContent = text;
    }

    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    addEventListener(name, handler) { this.listeners[name] = handler; }
    setAttribute() {}
}

function find(node, condition) {
    if (condition(node)) return node;
    for (const child of node.children) {
        const found = find(child, condition);
        if (found) return found;
    }
}

function fixture(initialState) {
    let state = initialState;
    let current = [55, 37];
    const calls = [];
    const circles = [];
    const mapEvents = {};
    const layer = {addTo: () => layer, on() {}, clearLayers() {}};
    const map = {
        attributionControl: {setPrefix(prefix) { this.prefix = prefix; }},
        setView: value => { current = value; },
        on: (name, handler) => { mapEvents[name] = handler; },
        getCenter: () => ({wrap: () => ({lat: current[0], lng: current[1]})}),
        dragging: {moving: () => false},
        invalidateSize() {},
        remove() {}
    };
    const window = {
        L: {map: () => map,
            tileLayer: (_, options) => { map.tileAttribution = options.attribution; return layer; },
            control: {zoom: () => layer},
            layerGroup: () => layer, marker: () => layer, circleMarker: () => layer, divIcon: value => value,
            circle: (point, options) => { circles.push([[...point], options.radius]); return layer; }},
        requestAnimationFrame: callback => callback(),
        setInterval() {},
        clearInterval() {},
        confirm: () => true
    };
    const body = new Node('body');
    const status = new Node('p');
    vm.runInNewContext(source, {window, navigator: {geolocation: {getCurrentPosition: callback => callback({coords: {latitude: 56, longitude: 38}})}},
        document: {createElement: tag => new Node(tag)}, Option: class extends Node {
            constructor(label, value) { super('option', label); this.value = value; }
        }});
    let push;
    const release = window.datingGame.mount({body, status, invitationToken: 'dating_test', getMapCenter: () => current,
        api: async (route, method, data) => {
            calls.push([route, method, data]);
            return state;
        }, subscribe: refresh => { push = refresh; }});
    const click = label => find(body, node => node.tagName === 'button' && node.textContent === label).listeners.click();
    const actions = () => calls.flatMap(([, , data]) => data ? [JSON.parse(JSON.stringify(data))] : []);
    return {body, current: () => [...current], map, mapEvents, push, release, click, actions, calls, circles, setState: next => { state = next; }};
}

const profile = {age: 30, gender: 'female'};
const round = {round_closes_at: '2026-12-13T23:00:00Z', participants: [], profile};

test('uses the group map Leaflet link and retains OpenStreetMap attribution', async () => {
    const game = fixture(round);
    await settle();
    assert.equal(game.map.attributionControl.prefix,
        '<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
    assert.match(game.map.tileAttribution, /openstreetmap\.org\/copyright/);
    game.release();
});

test('opening from a QR and centering with GPS only save a point after an explicit join', async () => {
    const game = fixture({...round, profile: {age: 30, gender: 'other'}});
    await settle();
    assert.ok(find(game.body, node => node.textContent.startsWith('Следующий раунд в ')));
    game.click('Мой район');
    assert.deepEqual(game.current(), [56, 38]);
    game.click('Сохранить точку в центре');
    assert.deepEqual(game.actions(), []);
    assert.equal(game.calls.some(([, method]) => method === 'POST'), false);
    const gender = find(game.body, node => node.tagName === 'select');
    assert.equal(gender.required, true);
    assert.equal(gender.value, '');
    assert.deepEqual(gender.children.map(option => option.value), ['', 'female', 'male']);
    gender.value = 'female';
    find(game.body, node => node.tagName === 'form').listeners.submit({preventDefault() {}});
    await settle();
    assert.deepEqual(game.actions(), [{action: 'join', round_closes_at: round.round_closes_at, latitude: 56, longitude: 38,
        age: 30, gender: 'female', adult_confirmed: true}]);
    assert.deepEqual(game.calls.filter(([, method]) => method === 'POST').map(([route]) => route), ['invite/dating_test/', 'lobby/']);
    game.release();
});

test('a live update opens pair controls and only manual panning sends position', async () => {
    const game = fixture(round);
    await settle();
    game.setState({...round, pair: {id: 42, stage: 'place', my_symbol: 'yin'}});
    await game.push();
    game.click('Мой район');
    assert.deepEqual(game.actions(), []);
    game.mapEvents.dragstart();
    game.map.setView([57, 39]);
    game.mapEvents.moveend();
    await settle();
    assert.deepEqual(game.actions(), [{action: 'movement_started', pair_id: 42},
        {action: 'position', pair_id: 42, latitude: 57, longitude: 39}]);
    game.release();
});

test('a follow-up can be declined after privately answering yes', async () => {
    const game = fixture({...round, pair: {id: 42, stage: 'followup', my_showed_interest: true}});
    await settle();
    assert.equal(find(game.body, node => node.textContent === 'Хочу ещё встретиться'), undefined);
    game.click('Нет, в лобби');
    await settle();
    assert.deepEqual(game.actions(), [{action: 'answer', pair_id: 42, yes: false}]);
    game.release();
});

test('a live pair restores its deadline and 30 m overlap and displays closure feedback', async () => {
    const pair = {id: 42, stage: 'place', my_symbol: 'yin', deadline_at: round.round_closes_at,
        overlap_place: {latitude: 56, longitude: 38}, overlap_started_at: null};
    const game = fixture({...round, pair});
    await settle();
    assert.ok(find(game.body, node => node.textContent.startsWith('Подтвердите встречу до ')));
    assert.deepEqual(game.circles, [[[56, 38], 30]]);
    assert.equal(find(game.body, node => node.textContent.startsWith('Осталось ')), undefined);
    game.setState({...round, pair: {...pair, overlap_started_at: new Date().toISOString()}});
    await game.push();
    assert.ok(find(game.body, node => node.textContent.startsWith('Осталось ')));
    game.setState({...round, pair: {...pair, overlap_started_at: null}});
    await game.push();
    assert.equal(find(game.body, node => node.textContent.startsWith('Осталось ')), undefined);
    game.setState({...round, pair: {id: 42, stage: 'closed', close_reason: 'round_timeout'}});
    await game.push();
    assert.ok(find(game.body, node => node.textContent === 'Время подтверждения вышло.'));
    game.release();
});
