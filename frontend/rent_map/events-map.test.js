const assert = require('node:assert/strict');
const fs = require('node:fs');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(require.resolve('./code.js'), 'utf8');

function section(start, end) {
  const offset = source.indexOf(start);
  const limit = source.indexOf(end, offset);
  assert.ok(offset >= 0 && limit > offset);
  return source.slice(offset, limit);
}

test('switching from people to events fits the first set of event bounds', async () => {
  const pressed = { getAttribute: () => 'true', setAttribute() {} };
  const bounds = [[55, 37], [56, 38]];
  const fitted = [];
  const groupFit = { hidden: true };
  const context = {
    state: { auth: { auth_token: 'token' }, serviceMarkers: [], markers: {} },
    el: { groupPeople: pressed, groupEvening: pressed, groupMapFilters: {}, profilePointEdit: {} },
    $: id => id === 'groupFit' ? groupFit : {}, leaveEvening() {}, closeGroupMenu() {}, renderServiceOwnPoint() {},
    withServiceOwnPoint: points => points, fitMapPoints: points => fitted.push(points),
    eveningControls() {}, setMapStatus() {},
    eveningActive: false, groupOffersActive: false, eveningFitDone: true, eveningBounds: [],
  };
  vm.runInNewContext(section('function fitEveningBounds(', 'function eveningPointIcon('), context);
  context.chooseEveningChat = () => context.fitEveningBounds(bounds);
  await vm.runInNewContext(
    section('async function openEvening(', "el.groupEvening.addEventListener('click', openEvening);") +
      'openEvening();', context);
  assert.deepEqual(fitted, [bounds]);
  assert.equal(groupFit.hidden, false);
  context.fitEveningBounds([]);
  assert.equal(groupFit.hidden, true);
  assert.deepEqual(fitted, [bounds]);
});

test('event reload preserves the fit button while pending and ignores a stale failure', async () => {
  const groupFit = { hidden: false };
  const requests = [];
  const fitted = [];
  const errors = [];
  const context = {
    state: {},
    eveningActive: true, groupOffersActive: false, eveningChatId: '', eveningRequest: 0,
    sharedEveningEvent: null, meetupFilter: { value: 'mine' },
    eveningBounds: [[55, 37]], eveningMarkers: [], meetupEventMarkers: [],
    meetupData: {}, meetupResult: {}, meetupGo: {}, meetupBusy: false,
    $: () => groupFit, eveningControls() {},
    groupMapParams: () => ({}), serviceAuthRequest: async () => ({}),
    loadEveningBot: () => new Promise((_, reject) => requests.push(reject)),
    withServiceOwnPoint: points => [...points, [56, 38]],
    fitMapPoints: points => fitted.push(points),
    setMapError: message => errors.push(message),
  };
  const fit = source.match(/state\.fitEveningMap = function \(\) \{[\s\S]*?\n    \};/)[0];
  vm.runInNewContext(fit + section('async function loadEvening()', '\n    }\n') + '\n    }', context);
  const stale = context.loadEvening();
  const latest = context.loadEvening();
  assert.equal(groupFit.hidden, false);
  context.state.fitEveningMap();
  assert.deepEqual(fitted, [[[55, 37], [56, 38]]]);
  requests[0](new Error('stale'));
  await stale;
  assert.equal(groupFit.hidden, false);
  assert.deepEqual(errors, []);
  requests[1](new Error('latest'));
  await latest;
  assert.equal(groupFit.hidden, true);
  assert.equal(errors.length, 1);

  context.eveningFitDone = true;
  vm.runInNewContext(section('function fitEveningBounds(', 'function eveningPointIcon('), context);
  context.fitEveningBounds([]);
  assert.equal(groupFit.hidden, false);
  context.state.fitEveningMap();
  assert.deepEqual(fitted, [[[55, 37], [56, 38]], [[56, 38]]]);

  context.withServiceOwnPoint = points => points;
  context.fitEveningBounds([]);
  assert.equal(groupFit.hidden, true);
});

function goHarness({ zoom = 8, ownPoint = [0, 0], bounds = [0, 1] } = {}) {
  let click;
  const fits = [];
  const sent = [];
  const status = {};
  const result = {};
  const nearbyBounds = {};
  const meetupGo = { addEventListener: (_, listener) => { click = listener; } };
  const context = {
    meetupGo,
    meetupData: {},
    meetupBusy: false,
    meetupRadius: 50000,
    meetupStatus: status,
    meetupResult: result,
    meetupEventMarkers: [
      { id: 1, coords: [0, 0.1], matchesFilter: true },
      { id: 2, coords: [0, -0.1], matchesFilter: true },
      { id: 3, coords: [0, 0.5], matchesFilter: true },
      { id: 4, coords: [0, 0.2], matchesFilter: false },
    ],
    eveningActive: true,
    eveningRequest: 1,
    serviceCoordinates: point => point,
    groupMapParams: () => ({}),
    serviceAuthRequest: async (_, options) => {
      sent.push(JSON.parse(JSON.stringify(options.json)));
      return { ok: true, data: { status: 'no_match' } };
    },
    state: {
      serviceOwnPoint: ownPoint,
      renderEvening() {},
      map: {
        getZoom: () => zoom,
        getBounds: () => ({
          getSouth: () => -1,
          getNorth: () => 1,
          getWest: () => bounds[0],
          getEast: () => bounds[1],
        }),
        getBoundsZoom: () => 8,
        fitBounds: by => fits.push(by),
      },
    },
    window: {
      L: {
        latLng: point => {
          assert.equal(point, ownPoint);
          return {
            distanceTo: coords => 111195 * Math.abs(((coords[1] - point[1] + 540) % 360) - 180),
            toBounds: diameter => {
              assert.equal(diameter, 100000);
              return nearbyBounds;
            },
          };
        },
      },
    },
  };
  vm.runInNewContext(section('function meetupInBounds(', 'function renderMeetupFilterCounts(') +
    section("meetupGo.addEventListener('click'", '    if (state.map) {'), context);
  return { click, fits, nearbyBounds, sent, status, result, context };
}

test('double tap marks the selected person to meet once', async () => {
  let doubleTap;
  const writes = [];
  const context = {
    marker: {on: (_, handler) => { doubleTap = handler; }},
    point: {uuid: 'person'}, state: {auth: {auth_token: 'token'}},
    serviceAuthRequest: async (_, options) => { writes.push(options.json); return {ok: true}; },
    setMapError: message => { throw new Error(message); }, window: {L: {DomEvent: {stopPropagation() {}}}},
  };
  vm.runInNewContext(section('var markingMeeting = false;', '          marker.bindPopup(document.createElement'), context);
  await doubleTap({});
  assert.equal(writes.length, 1);
  assert.equal(writes[0].target_uuid, 'person');
  assert.equal(writes[0].mark, 'meet');
  assert.equal(writes[0].value, true);
});

test('lobby trust links expose only connections between visible participants', () => {
  let options;
  const shown = {};
  const layer = name => ({getElement: () => ({classList: {toggle: (_, value) => { shown[name] = value; }}})});
  const context = {
    state: {auth: {user_uuid: 'self'}, map: {}, groupData: {
      nodes: [{id: 1, uuid: 'self'}, {id: 2, uuid: 'visible'}, {id: 3, uuid: 'hidden'}],
      links: [{source: 1, target: 2}, {source: 1, target: 3}],
    }, markers: {'link-0': layer('line0'), 'arrow-0': layer('arrow0'), 'link-1': layer('line1'), 'arrow-1': layer('arrow1')}},
    $(id) {
      assert.equal(id, 'groupFit');
      return {};
    },
    window: {datingMap: {attach: value => { options = value; return {}; }}},
    datingRequest() {}, openProfilePointPicker() {}, groupOwnPointPopup() {}, saveDatingProfileDetails() {}, subscribeDating() {}, datingStartParam: '', el: {},
  };
  vm.runInNewContext(section('var previousMapTab = null;', "    el.groupDating.addEventListener('click'"), context);
  options.onVisibleParticipants(['visible']);
  assert.deepEqual(shown, {line0: true, arrow0: true, line1: false, arrow1: false});
  options.onVisibleParticipants([]);
  assert.deepEqual(shown, {line0: false, arrow0: false, line1: false, arrow1: false});
});

test('Go fits the saved point from a wide view and sends only eligible events within 50 km', async () => {
  const { click, fits, nearbyBounds, sent } = goHarness({ zoom: 4 });
  await click();
  assert.deepEqual(fits, [nearbyBounds]);
  assert.deepEqual(sent, [{
    action: 'go', scope: 'world', participate: true, visible_event_ids: [1, 2],
  }]);
});

test('Go respects a closer user viewport and handles its wrapped world copy', async () => {
  const { click, fits, sent } = goHarness({ zoom: 9, bounds: [360, 361] });
  await click();
  assert.deepEqual(fits, []);
  assert.deepEqual(sent[0].visible_event_ids, [1]);
});

test('Go returns to the saved point from a closer viewport outside the nearby area', async () => {
  const { click, fits, nearbyBounds, sent } = goHarness({ zoom: 9, bounds: [20, 21] });
  await click();
  assert.deepEqual(fits, [nearbyBounds]);
  assert.deepEqual(sent[0].visible_event_ids, [1, 2]);
});

test('Go prompts for a saved point without fitting the map or making a request', async () => {
  const { click, fits, sent, status, result } = goHarness({ ownPoint: null });
  await click();
  assert.deepEqual(fits, []);
  assert.deepEqual(sent, []);
  assert.equal(result.hidden, false);
  assert.match(status.textContent, /Укажите свою точку/);
});

test('Event filter counts only matching events in both viewport and world totals', () => {
  const { context } = goHarness();
  context.meetupFilters = [['all', 'Все ивенты'], ['excluded', 'Исключённые']];
  context.meetupFilter = { value: 'excluded', options: [{}, {}] };
  vm.runInNewContext(section('function meetupInBounds(', 'var meetupStatus =') +
    '\nrenderMeetupFilterCounts();', context);
  assert.equal(context.meetupFilter.options[0].textContent, 'Все ивенты');
  assert.equal(context.meetupFilter.options[1].textContent, 'Исключённые (2 / 3)');

});


test('Zooming out groups nearby events across cell boundaries', async () => {
  const places = [
    { id: 1, title: 'Встреча', coords: [47, 47], status: 'enabled' },
    { id: 2, title: 'Прогулка', coords: [49, 49] },
  ];
  let scale = 32;
  const writes = [];
  const context = {
    meetupData: { events: places },
    sharedPlace: null,
    meetupFilter: { value: 'all' },
    mine: false,
    bounds: [],
    meetupEventMarkers: [],
    eveningMarkers: [],
    params: {},
    request: 1,
    eveningRequest: 1, eveningActive: true,
    serviceAuthRequest: async (_, options) => { writes.push(options.json); return {ok: true}; },
    serviceCoordinates: place => place.coords,
    eveningEventIcon: () => ({}),
    meetupCard: place => place.title,
    state: {
      map: {
        project: ([x, y]) => ({ x: x * scale, y: y * scale }),
        getBoundsZoom: () => 10,
        getZoom: () => 10,
        getMaxZoom: () => 10,
      },
    },
    document: {
      createElement: () => ({
        style: {},
        children: [],
        append(...items) { this.children.push(...items); },
        appendChild(item) { this.children.push(item); },
      }),
    },
    window: {
      L: {
        marker: (coords, options) => ({
          coords,
          options,
          addTo() { return this; },
          events: {},
          on(name, handler) { this.events[name] = handler; return this; },
          setIcon(icon) { this.options.icon = icon; },
          bindPopup(popup) { this.popup = popup; return this; },
        }),
        divIcon: options => options,
        latLngBounds: coordinates => coordinates,
      },
    },
  };
  const renderMarkers = () => {
    context.eveningMarkers = [];
    vm.runInNewContext(section('var sharedMarker = null;', '          renderMeetupFilterCounts();'), context);
    return context.eveningMarkers;
  };

  const singles = renderMarkers();
  assert.equal(singles.length, 2);
  await singles[0].events.dblclick({});
  assert.equal(writes.length, 1);
  assert.equal(writes[0].action, 'place');
  assert.equal(writes[0].event_id, 1);
  assert.equal(writes[0].value, true);
  await singles[0].events.dblclick({});
  assert.equal(writes.length, 1);
  scale = 1;
  const markers = renderMarkers();
  assert.equal(markers.length, 1);
  assert.equal(markers[0].options.icon.html, '2');
  assert.deepEqual(markers[0].popup().children.map(details => details.children[0].textContent),
    ['Встреча', 'Прогулка']);
});
