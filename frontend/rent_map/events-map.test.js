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


test('Zooming out groups nearby events across cell boundaries', () => {
  const places = [
    { id: 1, title: 'Встреча', coords: [47, 47] },
    { id: 2, title: 'Прогулка', coords: [49, 49] },
  ];
  let scale = 32;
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

  assert.equal(renderMarkers().length, 2);
  scale = 1;
  const markers = renderMarkers();
  assert.equal(markers.length, 1);
  assert.equal(markers[0].options.icon.html, '2');
  assert.deepEqual(markers[0].popup().children.map(details => details.children[0].textContent),
    ['Встреча', 'Прогулка']);
});
