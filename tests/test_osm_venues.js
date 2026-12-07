'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

async function run() {
  const source = fs.readFileSync(path.join(__dirname, '../frontend/rent_map/code.js'), 'utf8');
  const start = source.indexOf('function initOsmVenues(');
  assert.ok(start >= 0);
  const end = source.indexOf('\n  function ', start + 1);
  const timers = new Map();
  const requests = [];
  const markers = [];
  const pane = { style: {} };
  let now = 0;
  let nextTimer = 0;
  let zoom = 13;
  let moveEnd;
  let west = 73.701;
  let east = 73.719;
  const map = {
    createPane(name) { assert.equal(name, 'osmVenues'); return pane; },
    getZoom: () => zoom,
    getCenter: () => ({ lng: (west + east) / 2 }),
    getBounds: () => ({
      getSouth: () => 15.681, getNorth: () => 15.699,
      getWest: () => west, getEast: () => east
    }),
    on(name, callback) { assert.equal(name, 'moveend'); moveEnd = callback; }
  };
  const leaflet = {
    layerGroup: () => ({ addTo: () => ({ clearLayers() { markers.length = 0; } }) }),
    divIcon(options) {
      assert.deepEqual(Array.from(options.iconSize), [48, 48]);
      return options;
    },
    marker(point, options) {
      assert.equal(options.pane, 'osmVenues');
      return {
        bindPopup(popup) {
          return { addTo() { markers.push({ point: Array.from(point), popup, options }); } };
        }
      };
    },
    Util: { wrapNum(value, [min, max], includeMax) {
      const length = max - min;
      return value === max && includeMax ? value : ((value - min) % length + length) % length + min;
    } }
  };
  const context = {
    window: { L: leaflet },
    document: { createElement: tag => ({ tag, append(...children) { this.children = children; } }) },
    Date: { now: () => now },
    AbortController,
    setTimeout(callback, delay) {
      timers.set(++nextTimer, { callback, delay });
      return nextTimer;
    },
    clearTimeout(id) { timers.delete(id); },
    fetch(url, options) {
      assert.equal(options.credentials, 'omit');
      assert.equal(options.referrerPolicy, 'no-referrer');
      const request = new URL(url);
      assert.equal(request.origin + request.pathname, 'https://maps.mail.ru/osm/tools/overpass/api/interpreter');
      return new Promise(resolve => requests.push({ query: request.searchParams.get('data'), resolve }));
    }
  };
  vm.runInNewContext(`${source.slice(start, end)}\ninitOsmVenues`, context)(map);
  assert.equal(pane.style.zIndex, '399');
  assert.equal(timers.size, 0);
  function startFetch() {
    assert.equal(timers.size, 1);
    const [id, timer] = timers.entries().next().value;
    timers.delete(id);
    now += timer.delay;
    return timer.callback();
  }
  function respond(request, elements) {
    request.resolve({ ok: true, json: async () => ({ elements }) });
  }

  zoom = 14;
  moveEnd();
  const goaFetch = startFetch();
  const bounds = '(15.68,73.70,15.70,73.72)';
  assert.equal(requests[0].query, '[out:json][timeout:5];(' +
    `nwr["amenity"="events_venue"]${bounds};nwr["amenity"="community_centre"]${bounds};` +
    `nwr["amenity"="arts_centre"]${bounds};nwr["leisure"="dance"]${bounds};` +
    `nwr["shop"="massage"]${bounds};nwr["amenity"="cafe"]["events_venue"="yes"]${bounds};` +
    ');out center 200;');
  const goana = { type: 'node', id: 11387504720, lat: 15.6807635, lon: 73.7076085, tags: { name: 'Goana' } };
  const untrustedName = '<img src=x onerror=alert(1)>';
  const otherVenues = [
    [{ amenity: 'community_centre' }, 'Общественный центр'],
    [{ amenity: 'arts_centre' }, 'Центр искусств'],
    [{ leisure: 'dance' }, 'Танцевальный зал'],
    [{ shop: 'massage' }, 'Массажный салон'],
    [{ amenity: 'cafe', events_venue: 'yes' }, 'Кафе с мероприятиями'],
  ];
  respond(requests[0], [goana, { type: 'way', center: { lat: 15.689, lon: 73.71 } },
    { type: 'relation', center: { lat: 15.69, lon: 73.715 }, tags: { name: untrustedName } },
    ...otherVenues.map(([tags], id) => ({ type: 'node', id: id + 1, lat: 15.685, lon: 73.705, tags })),
    { ...goana }]);
  await goaFetch;
  assert.deepEqual(markers.slice(0, 3).map(marker => marker.point),
    [[goana.lat, goana.lon], [15.689, 73.71], [15.69, 73.715]]);
  assert.deepEqual(markers.map(marker => marker.popup.children[0].textContent),
    ['Goana', 'Площадка для мероприятий', untrustedName, ...otherVenues.map(([, label]) => label)]);
  assert.equal(markers[0].popup.children[1].textContent, 'Площадка для мероприятий · OpenStreetMap');

  west += 0.0005;
  east += 0.0005;
  moveEnd();
  assert.equal(requests.length, 1);
  assert.equal(timers.size, 0);
  assert.equal(markers.length, 3 + otherVenues.length);

  west += 1;
  east += 1;
  moveEnd();
  const staleFetch = startFetch();
  assert.equal(now >= 4750, true);
  assert.equal(requests.length, 2);
  west = 179.99;
  east = 180.01;
  moveEnd();
  assert.equal(requests.length, 2);
  respond(requests[1], [goana]);
  await staleFetch;
  assert.equal(markers.length, 0);
  const dateLineFetch = startFetch();
  assert.ok(requests[2].query.includes('(15.68,179.98,15.70,-179.98)'));
  respond(requests[2], [{ type: 'node', lat: 15.69, lon: -179.999 }]);
  await dateLineFetch;
  assert.deepEqual(markers[0].point, [15.69, 180.001]);

  zoom = 13;
  moveEnd();
  assert.equal(markers.length, 0);
  west = 73.701;
  east = 73.719;
  zoom = 14;
  moveEnd();
  assert.equal(markers[0].options.alt, 'Goana');
  assert.equal(requests.length, 3);
  assert.equal(timers.size, 0);
  console.log('OSM venue map checks passed');
}

run().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
