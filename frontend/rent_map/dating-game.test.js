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
        this.classList = {add() {}, toggle() {}};
    }

    append(...children) {
        this.children.push(...children);
        for (const child of children) child.parentElement = this;
    }
    insertBefore(child, reference) {
        const index = this.children.indexOf(reference);
        this.children.splice(index < 0 ? this.children.length : index, 0, child);
        child.parentElement = this;
    }
    replaceChildren(...children) { this.children = []; this.append(...children); }
    addEventListener(name, handler) { this.listeners[name] = handler; }
    removeEventListener(name) { delete this.listeners[name]; }
    setAttribute(name, value) {
        this.attributes ??= {};
        this.attributes[name] = value;
    }

    getAttribute(name) {
        return this.attributes?.[name] ?? null;
    }
    showModal() { this.open = true; }
    close() { this.open = false; this.listeners.close?.(); }

    focus() {}
    querySelector(selector) {
        return find(this, node => node.className === selector.slice(1));
    }
    after(node) {
        const siblings = this.parentElement.children;
        siblings.splice(siblings.indexOf(this) + 1, 0, node);
        node.parentElement = this.parentElement;
    }
    remove() {
        const siblings = this.parentElement.children;
        siblings.splice(siblings.indexOf(this), 1);
        this.parentElement = undefined;
    }
}

function find(node, condition) {
    if (condition(node)) return node;
    for (const child of node.children) {
        const found = find(child, condition);
        if (found) return found;
    }
}

function fixture(initialState, shared = false, extra = {}) {
    let state = initialState;
    let current = [55, 37];
    let zoom = 11;
    const calls = [];
    const circles = [];
    const mapEvents = {};
    const markers = [];
    const layer = {addTo: () => layer, on() {}, clearLayers() { markers.length = 0; }};
    const mapNode = new Node('div');
    const profileControl = new Node('div');
    const trustArrows = new Node('button', 'Стрелки доверия');
    profileControl.append(trustArrows);
    let removed = false, layerRemoved = false, mapsCreated = 0;
    const map = {
        attributionControl: {setPrefix(prefix) { this.prefix = prefix; }},
        setView: (value, nextZoom) => { current = value; zoom = nextZoom ?? zoom; },
        getZoom: () => zoom,
        fitBounds() {},
        getContainer: () => mapNode,
        off: (name) => { delete mapEvents[name]; },
        removeLayer: () => { layerRemoved = true; },
        on: (name, handler) => { mapEvents[name] = handler; },
        getCenter: () => ({wrap: () => ({lat: current[0], lng: current[1]})}),
        dragging: {moving: () => false},
        invalidateSize() {},
        remove() { removed = true; }
    };
    const window = {
        AbortController,
        clearMiniAppError(target) { target.textContent = ''; },
        showMiniAppError(target, options) { target.textContent = options.title; },
        L: {map: () => { mapsCreated++; return map; },
            tileLayer: (_, options) => { map.tileAttribution = options.attribution; return layer; },
            control: {zoom: () => layer},
            layerGroup: () => layer, marker: (point, options) => {
                const marker = {point, options, events: {}, addTo() { markers.push(this); return this; },
                    on(name, handler) { this.events[name] = handler; return this; }, bindPopup(factory) { this.popup = factory; return this; }};
                return marker;
            }, circleMarker: () => layer, divIcon: value => value,
            circle: (point, options) => { circles.push([[...point], options.radius]); return layer; }},
        requestAnimationFrame: callback => callback(),
        setInterval: extra.setInterval || (() => {}),
        clearInterval() {},
        setTimeout, clearTimeout,
        confirm: () => true
    };
    const body = new Node('body');
    const status = new Node('p');
    vm.runInNewContext(source, {window, Date: extra.Date || Date, navigator: {geolocation: {getCurrentPosition: callback => callback({coords: {latitude: 56, longitude: 38}})}},
        document: {createElement: tag => new Node(tag), getElementById: id => shared && id === 'groupTrustArrows' ? trustArrows : undefined}, Option: class extends Node {
            constructor(label, value) { super('option', label); this.value = value; }
        }});
    let push;
    const release = window.datingGame.mount({body, status, ...extra, sharedMap: shared ? map : undefined, invitationToken: 'dating_test', getMapCenter: () => ({center: current, zoom}),
        api: async (route, method, data) => {
            calls.push([route, method, data]);
            if (route.startsWith('invite/') && !method && extra.invitePreview) return extra.invitePreview;
            if (data?.action === 'open' && extra.openParticipant) state = await extra.openParticipant(state);
            return state;
        }, subscribe: refresh => { push = refresh; }});
    const click = label => find(body, node => node.tagName === 'button' && node.textContent === label).listeners.click();
    const actions = () => calls.flatMap(([, , data]) => data ? [JSON.parse(JSON.stringify(data))] : []);
    return {body, status, current: () => [...current], map, mapEvents, push, release, click, actions, calls, circles, markers, profileControl, trustArrows, mapState: () => ({removed, layerRemoved, mapsCreated}), setState: next => { state = next; }};
}

test('shared map is reused and its game handlers and layer are removed on exit', async () => {
    const game = fixture(round, true);
    await settle();
    assert.equal(game.mapState().mapsCreated, 0);
    assert.ok(game.mapEvents.dragstart);
    assert.ok(game.mapEvents.moveend);
    game.release();
    assert.deepEqual(game.mapState(), {removed: false, layerRemoved: true, mapsCreated: 0});
    assert.equal(game.mapEvents.dragstart, undefined);
    assert.equal(game.mapEvents.moveend, undefined);
});


test('a new round opens the lobby dialog once after joined players return to the profile map', async () => {
    const game = fixture({...round, joined: true}, true);
    await settle();
    const lobby = find(game.body, node => node.tagName === 'dialog' && node.className === 'dating-card dating-game-person-dialog');
    assert.equal(Boolean(lobby.open), false);
    game.setState({...round, round_closes_at: '2026-12-14T23:00:00Z', joined: false});
    await game.push();
    assert.equal(lobby.open, true);
    assert.equal(game.trustArrows.hidden, true);
    lobby.close();
    await game.push();
    assert.equal(lobby.open, false);
    game.release();
});

test('shared map puts lobby above trust arrows and keeps profile, invite and closed result in its dialog', async () => {
    const profileUrl = 'https://t.me/example_bot?start=profile_example';
    const game = fixture({...round, joined: true, participants: [], pair: {stage: 'closed', close_reason: 'test_closed_reason', cancelled_profile_url: profileUrl}}, true,
        {saveProfileDetails: async () => {}, invite: () => {}});
    assert.equal(game.trustArrows.hidden, true);
    await settle();
    assert.equal(game.trustArrows.hidden, false);
    const lobbyButton = game.profileControl.children.find(node => node.textContent === 'Лобби');
    assert.ok(lobbyButton);
    assert.equal(game.profileControl.children.indexOf(lobbyButton) + 1, game.profileControl.children.indexOf(game.trustArrows));
    assert.equal(lobbyButton.hidden, false);
    const lobby = find(game.body, node => node.tagName === 'dialog' && node.className === 'dating-card dating-game-person-dialog');
    assert.ok(lobby);
    assert.ok(find(lobby, node => node.textContent === 'Мой профиль'));
    assert.ok(find(lobby, node => node.textContent === 'Пригласить'));
    assert.ok(find(lobby, node => node.tagName === 'p'));
    assert.equal(find(lobby, node => node.textContent === 'Профиль доверия в Telegram')?.href, profileUrl);
    lobbyButton.listeners.click();
    assert.equal(lobby.open, true);
    const editProfile = find(lobby, node => node.textContent === 'Мой профиль');
    editProfile.listeners.click();
    assert.ok(find(lobby, node => node.className === 'dating-game-sheet dating-game-profile-completion'));
    assert.equal(editProfile.hidden, true);
    lobby.close();
    assert.equal(find(lobby, node => node.className === 'dating-game-sheet dating-game-profile-completion'), undefined);
    lobbyButton.listeners.click();
    assert.equal(lobby.open, true);
    assert.equal(editProfile.hidden, false);
    editProfile.listeners.click();
    const form = find(lobby, node => node.className === 'dating-game-sheet dating-game-profile-completion');
    game.setState({...round, round_closes_at: '2026-12-14T23:00:00Z', joined: false});
    await game.push();
    assert.equal(lobby.open, true);
    assert.equal(find(lobby, node => node.className === 'dating-game-sheet dating-game-profile-completion'), form);
    assert.equal(editProfile.hidden, true);
    game.release();
    assert.equal(game.trustArrows.hidden, undefined);
    assert.equal(game.profileControl.children.includes(lobbyButton), false);
});

test('missing point opens editor and cancelling returns without saving', async () => {
    let cancelled = 0, saved = 0, picker;
    const game = fixture(round, false, {openProfilePointPicker: options => { picker = options; }, onCancelPoint: () => { cancelled++; }});
    await settle();
    picker.onCancel();
    assert.equal(cancelled, 1);
    assert.equal(saved, 0);
    game.release();
});

test('invitation area centers only a missing point without saving it', async () => {
    let saved = 0;
    const invitePreview = {inviter: {pseudonym: 'Анна', area: {latitude: 48, longitude: 11}}};
    const game = fixture(round, false, {invitePreview, openProfilePointPicker: () => {}});
    await settle();
    assert.deepEqual(game.current(), [48, 11]);
    assert.equal(game.map.getZoom(), 15);
    assert.ok(find(game.body, node => node.textContent.includes('Приглашает Анна')));
    assert.equal(saved, 0);
    game.release();
});

test('missing invitation area keeps the camera while choosing a new point', async () => {
    const game = fixture(round, false, {invitePreview: {inviter: {pseudonym: 'Анна', area: null}},
        openProfilePointPicker: () => {}});
    await settle();
    assert.deepEqual(game.current(), [55, 37]);
    assert.deepEqual(game.current(), [55, 37]);
    game.release();
});

test('missing invitation area leaves the camera and saved point unchanged', async () => {
    const invitePreview = {inviter: {pseudonym: 'Анна', area: null}};
    const game = fixture({...round, game_point: {latitude: 56, longitude: 38}}, false,
        {invitePreview, openProfilePointPicker: async () => { throw new Error('unexpected save'); }});
    await settle();
    assert.deepEqual(game.current(), [55, 37]);
    assert.deepEqual(game.current(), [55, 37]);
    game.release();
});

test('invitation area does not move an existing saved point or camera', async () => {
    const game = fixture({...round, game_point: {latitude: 56, longitude: 38}}, false,
        {invitePreview: {inviter: {pseudonym: 'Анна', area: {latitude: 48, longitude: 11}}},
            openProfilePointPicker: async () => { throw new Error('unexpected save'); }});
    await settle();
    assert.deepEqual(game.current(), [55, 37]);
    assert.deepEqual(game.current(), [55, 37]);
    game.release();
});

test('saved point does not automatically open editor', async () => {
    const game = fixture({...round, game_point: {latitude: 55, longitude: 37}}, false, {openProfilePointPicker: async () => {}});
    await settle();
    assert.deepEqual(game.current(), [55, 37]);
    assert.equal(find(game.body, node => node.className === 'dating-game-join').textContent, 'Вход');
    game.release();
});

test('a complete main profile joins directly from the map showing only the saved point', async () => {
    const game = fixture({...round, game_point: {latitude: 55, longitude: 37},
        profile: {gender:'female',dob:'1996-04-23',age:87}});
    await settle();
    assert.equal(game.markers.length, 1);
    assert.equal(find(game.body, node => node.tagName === 'form'), undefined);
    assert.ok(find(game.body, node => node.textContent === 'Нажмите Пойти, отметьте симпатии - получите приглашение!'));
    game.click('Пойти');
    await settle();
    assert.equal(find(game.body, node => node.tagName === 'form'), undefined);
    assert.deepEqual(game.actions(), [{action:'join',round_closes_at:round.round_closes_at,latitude:55,longitude:37}]);
    game.release();
});

test('the entry countdown runs from the round time and a saved birth year requires only month and day', async () => {
    const closes = new Date(Date.now() + 90000).toISOString();
    const game = fixture({...round, round_closes_at: closes, game_point: {latitude: 55, longitude: 37},
        profile: {gender:'female',dob:'1996',age:87}});
    await settle();
    const timer = find(game.body, node => node.textContent.startsWith('Следующий раунд в '));
    assert.match(timer.textContent, /через 1:(?:[123]\d)$/);
    game.click('Пойти');
    assert.equal(find(game.body, node => node.tagName === 'select'), undefined);
    assert.equal(find(game.body, node => node.tagName === 'input' && Number(node.max) > 31), undefined);
    find(game.body, node => node.tagName === 'input' && node.max === '12').value = '4';
    find(game.body, node => node.tagName === 'input' && node.max === '31').value = '23';
    await find(game.body, node => node.tagName === 'form').listeners.submit({preventDefault() {}});
    await settle();
    assert.deepEqual(game.actions(), [{action:'join',round_closes_at:closes,latitude:55,longitude:37,dob:'1996-04-23'}]);
    game.release();
});

test('my profile updates edited fields and preserves an unchanged partial birth date', async () => {
    const saved = [];
    const game = fixture({...round, game_point: {latitude: 55, longitude: 37},
        profile: {gender:'female',dob:'1996-04'}}, false, {saveProfileDetails: async data => { saved.push(data); }});
    await settle();
    game.click('Мой профиль');
    const gender = find(game.body, node => node.tagName === 'select');
    assert.equal(gender.value, 'female');
    gender.value = 'male';
    game.click('Отмена');
    assert.deepEqual(saved, []);

    game.click('Мой профиль');
    find(game.body, node => node.tagName === 'select').value = 'male';
    await find(game.body, node => node.tagName === 'form').listeners.submit({preventDefault() {}});
    assert.deepEqual(JSON.parse(JSON.stringify(saved)), [{gender:'male'}]);

    game.click('Мой профиль');
    find(game.body, node => node.tagName === 'input' && node.max === '31').value = '23';
    await find(game.body, node => node.tagName === 'form').listeners.submit({preventDefault() {}});
    assert.deepEqual(JSON.parse(JSON.stringify(saved)), [{gender:'male'}, {dob:'1996-04-23'}]);
    assert.deepEqual(game.actions(), []);
    game.release();
});

test('lobby filters only change displayed participants', async () => {
    const participants = [
        {person_id: 1, latitude: 55, longitude: 37, age: 25, liked: true},
        {person_id: 2, latitude: 56, longitude: 38, age: 45, liked: false},
    ];
    const filters = {category: 'all', minAge: '', maxAge: ''};
    const game = fixture({...round, joined: true, participants}, false, {filters});
    await settle();
    assert.equal(game.markers.length, 2);
    let filter = find(game.body, node => node.tagName === 'select');
    filter.value = 'liked';
    filter.listeners.change();
    assert.equal(game.markers.length, 1);
    filter = find(game.body, node => node.tagName === 'select');
    filter.value = 'all';
    filter.listeners.change();
    let ages = [];
    function collect(node) { if (node.tagName === 'input' && node.type === 'number') ages.push(node); node.children.forEach(collect); }
    collect(game.body);
    ages[0].value = '30';
    ages[0].listeners.change();
    assert.equal(game.markers.length, 1);
    assert.equal(find(game.body, node => node.tagName === 'summary').getAttribute('aria-label'), 'Фильтры, есть активные');
    assert.deepEqual(game.actions(), []);
    game.release();

    const reopened = fixture({...round, joined: true, participants}, false, {filters});
    await settle();
    assert.equal(reopened.markers.length, 1);
    reopened.click('Сбросить');
    assert.equal(reopened.markers.length, 2);
    assert.equal(find(reopened.body, node => node.tagName === 'summary').getAttribute('aria-label'), 'Фильтры');
    assert.deepEqual(reopened.actions(), []);
    reopened.release();
});
test('shared own card opens picker, saves and cleans up', async () => {
    let picker, edit, cleaned = 0;
    const game = fixture({...round, game_point: {latitude: 55, longitude: 37}}, true, {
        openProfilePointPicker: options => { picker = options; return () => { cleaned++; }; },
        ownPointPopup: callback => { edit = callback; return {}; },
    });
    await settle();
    game.markers[0].popup(); edit();
    assert.deepEqual(Array.from(picker.coords), [55, 37]);
    picker.onSave({latitude: 56, longitude: 38});
    assert.deepEqual(Array.from(game.markers[0].point), [56, 38]);
    game.release(); assert.equal(cleaned, 1);
});

test('shared first point cancellation returns to previous tab', async () => {
    let picker, cancelled = 0;
    const game = fixture(round, true, {openProfilePointPicker: options => { picker = options; }, onCancelPoint: () => { cancelled++; }});
    await settle(); assert.equal(picker.coords, null); picker.onCancel();
    assert.equal(cancelled, 1); game.release();
});

for (const success of [true, false]) test(`server open ${success ? 'persists' : 'failure retains new participant'}`, async () => {
    const person = {person_id: 7, latitude: 55, longitude: 37, age: 30};
    const initial = {...round, joined: true, participants: [person]};
    const saved = {...initial, participants: [{...person, opened: true}]};
    const game = fixture(initial, false, {openParticipant: async () => { if (!success) throw new Error('open failed'); return saved; }});
    await settle();
    const filter = find(game.body, node => node.tagName === 'select');
    filter.value = 'new'; filter.listeners.change(); game.markers[0].events.click();
    await new Promise(resolve => setTimeout(resolve, 320)); await settle();
    assert.equal(game.markers.length, success ? 0 : 1);
    if (!success) assert.equal(find(game.body, node => node.className === 'dating-action-error').textContent, 'Не удалось выполнить действие.');
    game.release();
    if (success) {
        const again = fixture(saved); await settle();
        const nextFilter = find(again.body, node => node.tagName === 'select');
        nextFilter.value = 'new'; nextFilter.listeners.change();
        assert.equal(again.markers.length, 0); again.release();
    }
});


test('new filter hides profiles already opened on the server', async () => {
    const participants = [{person_id: 7, latitude: 55, longitude: 37, age: 30, liked: false, opened: true}];
    const game = fixture({...round, joined: true, participants});
    await settle();
    const filter = find(game.body, node => node.tagName === 'select');
    filter.value = 'new';
    filter.listeners.change();
    assert.equal(game.markers.length, 0);
    assert.deepEqual(game.actions(), []);
    game.release();
});

test('lobby markers open cards and toggle likes on double tap', async () => {
    const person = {person_id: 7, latitude: 55, longitude: 37, gender: 'male', age: 30, liked: false,
        telegram_profile_url: 'https://t.me/example_user', bot_profile_url: 'https://t.me/example_bot?start=profile_7'};
    const game = fixture({...round, joined: true, participants: [person]});
    await settle();
    game.markers[0].events.click();
    await new Promise(resolve => setTimeout(resolve, 320));
    assert.ok(find(game.body, node => node.textContent === 'Симпатия'));
    assert.ok(find(game.body, node => node.href === person.telegram_profile_url));
    game.markers[0].events.dblclick({originalEvent: {stopPropagation() {}}});
    assert.match(game.markers[0].options.icon.className, /dating-game-liked/);
    await settle();
    assert.deepEqual(game.actions().map(action => action.action), ['open', 'like']);
    game.release();
});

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

test('a shared map opens before joining and uses the lobby for the countdown and entry form', async () => {
    let now = Date.parse(round.round_closes_at) - 90_000;
    let tick;
    const savedPoint = {latitude: 55, longitude: 37};
    const entry = {...round, game_point: savedPoint, profile: {gender: 'female', dob: '1996-04'}};
    const game = fixture(entry, true, {
        Date: class extends Date { static now() { return now; } },
        setInterval(callback, delay) { if (delay === 200) tick = callback; },
        saveProfileDetails: async () => {},
        invite: () => {},
    });
    await settle();
    const lobbyButton = game.profileControl.children.find(node => node.textContent === 'Лобби');
    const lobby = find(game.body, node => node.tagName === 'dialog');
    const sheet = find(game.body, node => node.className === 'dating-game-sheet');
    assert.equal(lobbyButton.hidden, false);
    assert.equal(game.profileControl.children[game.profileControl.children.indexOf(lobbyButton) + 1], game.trustArrows);
    assert.ok(!lobby.open);
    assert.deepEqual(sheet.children, []);
    assert.deepEqual(game.actions(), []);

    lobbyButton.listeners.click();
    assert.equal(lobby.open, true);
    assert.ok(find(lobby, node => node.textContent.startsWith('Нажмите Пойти')));
    for (const label of ['Мой профиль', 'Пригласить', 'Закрыть', 'Пойти']) {
        assert.ok(find(lobby, node => node.tagName === 'button' && node.textContent === label));
    }
    const countdown = find(lobby, node => node.textContent.startsWith('Следующий раунд'));
    assert.match(countdown.textContent, /через 1:30$/);
    now += 1_000;
    tick();
    assert.match(countdown.textContent, /через 1:29$/);

    game.click('Пойти');
    assert.ok(find(lobby, node => node.tagName === 'form'));
    game.click('Закрыть');
    assert.equal(lobby.open, false);
    assert.equal(find(lobby, node => node.tagName === 'form'), undefined);
    assert.deepEqual(game.actions(), []);

    lobbyButton.listeners.click();
    game.click('Пойти');
    const form = find(lobby, node => node.tagName === 'form');
    find(form, node => node.tagName === 'input').value = '23';
    game.setState({...entry, joined: true});
    form.listeners.submit({preventDefault() {}});
    await settle();
    assert.deepEqual(game.actions(), [{action: 'join', round_closes_at: round.round_closes_at, ...savedPoint, dob: '1996-04-23'}]);
    assert.equal(lobby.open, false);
    assert.equal(find(lobby, node => node.tagName === 'form'), undefined);
    assert.equal(find(lobby, node => node.textContent === 'Пойти'), undefined);
    assert.equal(lobbyButton.hidden, false);
    game.release();
    assert.equal(game.profileControl.children.includes(lobbyButton), false);
});

test('a QR arrival saves the point separately and joins with only missing main profile fields', async () => {
    let picker;
    const game = fixture({...round, profile: {age: 87, gender: 'other', dob: '1996-04'}}, false, {openProfilePointPicker: options => { picker = options; }});
    await settle();
    assert.ok(find(game.body, node => node.textContent.startsWith('Следующий раунд в ')));
    game.map.setView([56, 38], 16);
    assert.deepEqual(game.current(), [56, 38]);
    picker.onSave({latitude: 56, longitude: 38});
    await settle();
    assert.equal(find(game.body, node => node.tagName === 'form'), undefined);
    assert.deepEqual(game.actions(), []);
    assert.equal(game.calls.some(([, method]) => method === 'POST'), false);

    assert.ok(find(game.body, node => node.textContent === 'Нажмите Пойти, отметьте симпатии - получите приглашение!'));
    game.click('Пойти');
    game.click('×');
    assert.equal(find(game.body, node => node.tagName === 'form'), undefined);
    assert.deepEqual(game.actions(), []);

    game.click('Пойти');
    const gender = find(game.body, node => node.tagName === 'select');
    assert.equal(gender.required, true);
    assert.equal(gender.value, '');
    assert.deepEqual(gender.children.map(option => option.value), ['', 'female', 'male']);
    gender.value = 'female';
    const day = find(game.body, node => node.tagName === 'input');
    assert.equal(day.required, true);
    assert.equal(day.max, '31');
    day.value = '23';
    find(game.body, node => node.tagName === 'form').listeners.submit({preventDefault() {}});
    await settle();
    assert.deepEqual(game.actions(), [{action:'join',round_closes_at:round.round_closes_at,latitude:56,longitude:38,dob:'1996-04-23',gender:'female'}]);
    assert.deepEqual(game.calls.filter(([, method]) => method === 'POST').map(([route]) => route), ['invite/dating_test/', 'lobby/']);
    game.release();
});

test('the game keeps and returns the group map center and zoom through all modes', async () => {
    const gamePoint = {latitude: 56, longitude: 38};
    const game = fixture({...round, game_point: gamePoint});
    await settle();
    assert.deepEqual(game.current(), [55, 37]);
    assert.equal(game.map.getZoom(), 11);

    game.map.setView([57, 39], 13);
    game.setState({...round, joined: true, game_point: gamePoint});
    await game.push();
    assert.deepEqual(game.current(), [57, 39]);
    game.setState({...round, pair: {id: 42, stage: 'place', my_symbol: 'yin', my_position: gamePoint}});
    await game.push();
    assert.deepEqual(game.current(), [57, 39]);

    const camera = game.release();
    assert.deepEqual(camera.center.wrap(), {lat: 57, lng: 39});
    assert.equal(camera.zoom, 13);
});

test('a live update opens pair controls and only manual panning sends position', async () => {
    const game = fixture(round);
    await settle();
    game.setState({...round, pair: {id: 42, stage: 'place', my_symbol: 'yin'}});
    await game.push();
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

test('cancelling a confirmed meeting discloses the profile only after confirmation', async () => {
    const pair = {id: 42, stage: 'followup'};
    const game = fixture({...round, pair});
    await settle();
    game.click('Отменить встречу');
    assert.ok(find(game.body, node => node.textContent === 'Если отмените встречу, второй участник увидит ваш профиль'));
    game.click('Оставить встречу');
    assert.deepEqual(game.actions(), []);
    game.click('Отменить встречу');
    const warning = find(game.body, node => node.className === 'dating-game-cancel');
    find(warning, node => node.textContent === 'Отменить встречу').listeners.click();
    await settle();
    assert.deepEqual(game.actions(), [{action: 'cancel', pair_id: 42, confirm_disclosure: true}]);

    const profileUrl = 'https://t.me/example_bot?start=profile_example';
    game.setState({...round, pair: {...pair, stage: 'closed', cancelled_profile_url: profileUrl}});
    await game.push();
    assert.equal(find(game.body, node => node.textContent === 'Профиль доверия в Telegram').href, profileUrl);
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
test('pair place markers toggle privately and show the matched place', async () => {
    const place = {id: 'venue:1', title: 'Кафе', lat: 55.1, lon: 37.1, kind: 'event', liked: true};
    const pair = {id: 42, stage: 'place', my_symbol: 'yin', places: [place], lit_place_ids: [],
        my_position: {latitude: 55, longitude: 37}, other_position: {latitude: 56, longitude: 38}};
    const game = fixture({...round, pair});
    await settle();
    assert.equal(game.markers.length, 3);
    const marker = () => game.markers.find(mark => mark.options.title?.includes(place.title));
    game.mapEvents.click({latlng: {wrap: () => ({lat: 57, lng: 39})}});
    assert.equal(marker().options.icon.html.textContent.startsWith('♥'), true);
    assert.match(marker().options.icon.html.getAttribute('aria-label'), /Вам нравится/);
    assert.equal(marker().options.icon.html.children[0].textContent, place.title);
    assert.equal(marker().options.icon.html.getAttribute('aria-pressed'), 'false');
    marker().options.icon.html.listeners.click({stopPropagation() {}});
    await settle();
    assert.deepEqual(game.actions(), [{action: 'toggle_place', pair_id: 42, place_id: place.id}]);
    game.setState({...round, pair: {...pair, lit_place_ids: [place.id]}});
    await game.push();
    assert.equal(marker().options.icon.html.getAttribute('aria-pressed'), 'true');
    game.setState({...round, pair: {...pair, stage: 'time', matched_place_id: place.id}});
    await game.push();
    assert.equal(game.markers.length, 3);
    assert.equal(marker().options.icon.iconSize[0], 60);
    assert.equal(marker().options.interactive, false);
});
