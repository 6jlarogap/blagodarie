const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

class Element {
  constructor(id) {
    this.id = id;
    this.children = [];
    this.handlers = {};
    this.attributes = {};
    this.dataset = {};
    this.className = '';
    this._textContent = '';
    this.innerHTML = '';
    this.value = '';
    this.checked = false;
    this.disabled = false;
    this.hidden = true;
    this.style = {};
    const classes = new Set();
    this.classList = {
      add(name) { classes.add(name); },
      remove(name) { classes.delete(name); },
      contains(name) { return classes.has(name); },
      toggle(name, enabled) {
        if (enabled) classes.add(name); else classes.delete(name);
        return Boolean(enabled);
      },
    };
  }
  get textContent() { return this._textContent; }
  set textContent(value) { this._textContent = String(value == null ? '' : value); this.children = []; }
    addEventListener(name, callback) { this.handlers[name] = callback; }
    focus() { this.focused = true; }
    click() { return this.trigger('click'); }
  async trigger(name, event = {}) {
    return this.handlers[name] ? this.handlers[name](event) : undefined;
  }
  appendChild(child) { this.children.push(child); return child; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] || null; }
  removeAttribute(name) { delete this.attributes[name]; }
  getBoundingClientRect() { return { top: this.top || 0 }; }
  querySelectorAll() { return []; }
  reset() {}
}

function makePage(search, apiRequest, noLeaflet = false, clock = Date) {
  const elements = new Map();
  const domEvents = {};
  const windowEvents = {};
  const documentEvents = {};
  const telegramEvents = {};
  const document = {
    title: 'Map test',
    visibilityState: 'visible',
    body: new Element('body'),
    getElementById(id) {
      if (!elements.has(id)) {
        const element = new Element(id);
        if (id === 'mapMenuButton') element.hidden = false;
        if (id === 'filterForm' || id === 'listPane') element.hidden = false;
        if (id === 'map') {
          element.parentNode = this.getElementById('mapArea');
          element.parentNode.parentNode = this.getElementById('mapPane');
        }
        if (id === 'servicePointHint') element.textContent = 'Двигайте карту под пином и нажмите «Указать здесь».';
        if (id === 'serviceSearchInput') element.placeholder = 'Поиск среди загруженных';
        if (id === 'serviceParticipantNoticeText') element.textContent = 'Чтобы увидеть точки участников, укажите удобное место встречи или отправления: двигайте карту под пином и нажмите «Указать здесь». Точку увидят исполнитель и подтверждённые участники этого предложения.';
        elements.set(id, element);
      }
      return elements.get(id);
    },
    createElement(tag) { return new Element(tag); },
    createTextNode(text) { return { textContent: String(text) }; },
    querySelectorAll() { return []; },
    addEventListener(name, callback) { documentEvents[name] = callback; },
  };
  const map = {
    options: null,
    center: { lat: 55.75222, lng: 37.61556 },
    zoom: 10,
    markers: [],
    fitBoundsCalls: [],
    explicitBounds: null,
    handlers: {},
    zoomControl: { setPosition(position) { this.position = position; } },
    invalidateSizeCalls: [],
    invalidateSize(options) {
      this.invalidateSizeCalls.push(options);
      if (this.driftOnInvalidate) {
        this.center = { lat: this.center.lat + 2, lng: this.center.lng - 3 };
        this.zoom -= 1;
        if (this.handlers.moveend) this.handlers.moveend();
      }
    },
    setView(coords, zoom) {
      this.center = Array.isArray(coords) ? { lat: coords[0], lng: coords[1] } : coords;
      this.zoom = zoom;
      this.explicitBounds = null;
      return this;
    },
    attributionControl: { setPrefix(prefix) { this.prefix = prefix; } },
    getCenter() { return this.center; },
    getZoom() { return this.zoom; },
    getBounds() {
      if (this.explicitBounds) return this.explicitBounds;
      const center = this.center;
      return {
        getSouth: () => center.lat - 1,
        getWest: () => center.lng - 1,
        getNorth: () => center.lat + 1,
        getEast: () => center.lng + 1,
      };
    },
    on(name, callback) { this.handlers[name] = callback; return this; },
    removeLayer(marker) { this.markers = this.markers.filter((item) => item !== marker); },
    closePopup() { this.closedPopup = true; this.openedPopup = null; },
    fire(name, event) { return this.handlers[name](event); },
    fitBounds(coords, options) {
      this.fitBoundsCalls.push({ coords, options });
      this.center = {
        lat: (coords[0][0] + coords[1][0]) / 2,
        lng: (coords[0][1] + coords[1][1]) / 2,
      };
      this.zoom = options.maxZoom;
      this.explicitBounds = {
        getSouth: () => Math.min(coords[0][0], coords[1][0]),
        getWest: () => Math.min(coords[0][1], coords[1][1]),
        getNorth: () => Math.max(coords[0][0], coords[1][0]),
        getEast: () => Math.max(coords[0][1], coords[1][1]),
      };
      return this;
    },
    panTo(coords) {
      this.panToCalls = this.panToCalls || [];
      this.panToCalls.push(coords);
      this.center = { lat: coords.lat, lng: coords.lng };
      if (this.handlers.moveend) this.handlers.moveend();
    },
  };
  const L = {
    map(_element, options) { map.options = options; return map; },
    tileLayer() { return { addTo() { return this; } }; },
    polyline(coords, options) { return { coords, options, addTo(target) { target.markers.push(this); return this; } }; },
    divIcon(options) { return options; },
    marker(coords, options) {
      return {
        coords,
        options,
        popup: null,
        addTo(target) { this._map = target; target.markers.push(this); return this; },
        bindPopup(popup) { this.popup = popup; return this; },
        openPopup() { this._map.openedPopup = this.popup; return this; },
      };
    },
  };
  const window = {
    L: noLeaflet ? null : L,
    location: { search, href: 'https://map.test/offer/' + search, origin: 'https://map.test', pathname: '/offer/' },
    history: { state: null, replaceState(_state, _title, url) { window.location.href = url; } },
    DOCUMENT_URL: null,
    innerHeight: 800,
    setTimeout() {},
    clearTimeout() {},
    requestAnimationFrame(callback) { callback(); },
    visualViewport: {
      height: 700,
      offsetTop: 0,
      handlers: {},
      addEventListener(name, callback) { this.handlers[name] = callback; },
      fire(name) { return this.handlers[name] && this.handlers[name](); },
    },
    Telegram: { WebApp: { onEvent(name, callback) { telegramEvents[name] = callback; } } },
    navigator: { clipboard: { async writeText(value) { window.copiedText = value; } } },
    get_api_url() { return 'https://api.test'; },
    check_auth: async () => ({ auth_token: 'token-secret', user_uuid: 'viewer-uuid' }),
    api_request: apiRequest,
    addEventListener(name, callback) {
      if (name === 'DOMContentLoaded') domEvents[name] = callback;
      else windowEvents[name] = callback;
    },
    fire(name) { return windowEvents[name] && windowEvents[name](); },
    _events: windowEvents,
  };
  vm.runInNewContext(fs.readFileSync('frontend/rent_map/code.js', 'utf8'), {
    window, document, URL, URLSearchParams, Number, Math, Object, String, Array, Boolean, Date: clock,
    encodeURIComponent, setTimeout, AbortController,
  }, { filename: 'frontend/rent_map/code.js' });
  return {
    window, document, map, elements, documentEvents, telegramEvents,
    async start() { return domEvents.DOMContentLoaded(); },
    get(id) { return document.getElementById(id); },
  };
}

function offer(sid, title, latitude, longitude) {
  return { offer_sid: sid, title, advance_amount: '25.00', address: 'Address', latitude, longitude };
}

async function serviceModeTest() {
  const calls = [];
  let failPut = false;
  let holdPut = null;
  let profilePoint = { latitude: 0, longitude: 0 };
  const offers = [offer('SERVICE0001', '<First & proposal>', 35, 40), offer('SERVICE0002', 'Second', 35, 40)];
  offers[0].photo_url = '/thumb-first.jpg';
  offers[0].address = '55.123, 37.456';
  offers[1].address = 'Mountain Base';
  const selected = Object.assign({}, offers[0]);
  const page = makePage('?service=on&offer_sid=SERVICE0001&auth_token=secret&mini_app=credential', async (url, options = {}) => {
    const path = new URL(url).pathname;
    calls.push({ path, options });
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/profile' && options.method === 'PUT') {
      if (holdPut) return new Promise((resolve) => { holdPut.resolve = resolve; });
      if (failPut) return { ok: false, status: 500, data: {} };
      profilePoint = options.json.latitude == null ? null : { latitude: options.json.latitude, longitude: options.json.longitude };
      return { ok: true, status: 200, data: {} };
    }
    if (path === '/api/profile') return { ok: true, status: 200, data: profilePoint || {} };
    if (path === '/api/service/map') {
      const pageNumber = Number(options.params.page || 0);
      return {
        ok: true,
        status: 200,
        data: {
          offers: pageNumber === 0 ? offers : [offer('SERVICE0003', 'Third', 36, 40)],
          selected_offer: pageNumber === 0 ? selected : null,
          page: pageNumber,
          next_page: pageNumber === 0 ? 1 : null,
        },
      };
    }
    if (path === '/api/rental/search/') return { ok: true, data: { offers: [] } };
    if (path === '/api/user/points/') return { ok: true, data: { points: [] } };
    return { ok: true, data: {} };
  });
  await page.start();
  assert.equal(page.get('serviceControlsBody').hidden, true, 'personal controls start collapsed');
  assert.match(page.map.attributionControl.prefix, /Leaflet/);
  await page.get('serviceShareMap').trigger('click');
  assert.equal(page.window.copiedText, 'https://map.test/offer/?service=on&offer_sid=SERVICE0001', 'share URL excludes unapproved query parameters');
  page.window.navigator.clipboard.writeText = async () => { throw new Error('clipboard unavailable'); };
  await page.get('serviceShareMap').trigger('click');
  assert.equal(page.get('mapStatus').textContent, 'Не удалось скопировать ссылку на карту.');
  const panelCenter = Object.assign({}, page.map.center);
  const panelZoom = page.map.zoom;
  const panelCalls = calls.length;
  await page.get('serviceControlsToggle').trigger('click');
  assert.equal(page.get('serviceControlsBody').hidden, false);
  assert.equal(page.get('serviceControlsToggle').textContent, 'Моё место');
  assert.equal(page.get('serviceControlsToggle').attributes['aria-expanded'], 'true');
  assert.deepEqual(page.map.center, panelCenter);
  assert.equal(page.map.zoom, panelZoom);
  assert.equal(calls.length, panelCalls, 'collapsing the panel does not call APIs');
  await page.get('serviceControlsToggle').trigger('click');
  assert.equal(page.get('serviceControlsBody').hidden, true);
  await page.get('serviceControlsToggle').trigger('click');
  assert.equal(page.get('serviceControlsBody').hidden, false);
  assert.equal(page.get('serviceControlsToggle').textContent, 'Моё место');
  assert.deepEqual(page.map.center, panelCenter);
  assert.equal(page.map.zoom, panelZoom);
  assert.equal(calls.length, panelCalls, 'expanding the panel does not call APIs');
  page.map.driftOnInvalidate = true;
  const initialCenter = Object.assign({}, page.map.center);
  const initialZoom = page.map.zoom;
  const initialOfferReads = calls.filter((call) => call.path === '/api/service/map').length;
  const initialPointWrites = calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').length;
  page.window.visualViewport.height = 620;
  await page.window.visualViewport.fire('resize');
  assert.deepEqual(page.map.center, initialCenter, 'offer map restores its geographic center after viewport resize');
  assert.equal(page.map.zoom, initialZoom, 'offer map keeps zoom after viewport resize');
  assert.equal(calls.filter((call) => call.path === '/api/service/map').length, initialOfferReads,
    'viewport resize does not reload offers');
  assert.equal(calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').length, initialPointWrites,
    'viewport resize does not save a point');
  assert.equal(page.get('map').parentNode.parentNode.style.height, '620px');
  assert.equal(typeof page.telegramEvents.viewportChanged, 'function', 'Telegram viewport changes are observed');
  page.map.driftOnInvalidate = false;
  page.window.visualViewport.height = 700;
  await page.telegramEvents.viewportChanged();
  assert.equal(page.get('map').parentNode.parentNode.style.height, '700px');
  page.window.visualViewport.height = 640;
  await page.window.fire('orientationchange');
  assert.equal(page.get('map').parentNode.parentNode.style.height, '640px');
  assert.equal(page.get('serviceOwnPointInfo').textContent, 'Точка сохранена');
  assert.equal(page.map.options.doubleClickZoom, true);
  assert.deepEqual(page.map.fitBoundsCalls[0].coords, [[0, 0], [35, 40]]);
  assert.deepEqual(page.map.center, { lat: 17.5, lng: 20 });
  assert.ok(page.window.location.href.includes('service_lat=17.5'));
  assert.equal(page.get('servicePointHint').textContent,
    'Двигайте карту под пином, затем нажмите «Сохранить точку».');
  assert.equal(page.get('serviceControls').hidden, true, 'map panels stay closed until the menu opens');
  await page.get('mapMenuButton').trigger('click');
  assert.equal(page.get('serviceControls').hidden, false);
  assert.equal(page.get('mapMenuButton').attributes['aria-expanded'], 'true');
  assert.equal(page.get('serviceCandidatePin').hidden, true);
  assert.equal(page.get('serviceSetPoint').hidden, false);
  assert.equal(page.get('servicePointHint').hidden, true, 'saved point hides the edit instruction');
  assert.equal(page.get('serviceSetPoint').textContent, 'Изменить точку');
  assert.equal(page.get('serviceCancelPoint').hidden, true, 'saved-point view does not show Cancel');
  const savedOwnMarker = page.map.markers.find((marker) => marker.options.icon);
  const beforeCancelWrites = calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').length;
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(page.get('serviceCandidatePin').hidden, false);
  assert.equal(page.get('servicePointHint').hidden, false, 'edit instruction appears only while editing');
  assert.equal(page.get('serviceSetPoint').textContent, 'Сохранить точку');
  assert.equal(page.get('serviceCancelPoint').hidden, false);
  page.map.setView([6, 7], 12);
  await page.get('serviceCancelPoint').trigger('click');
  assert.equal(calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').length, beforeCancelWrites,
    'cancel never writes the proposed map center');
  assert.equal(page.map.markers.find((marker) => marker.options.icon), savedOwnMarker, 'cancel keeps the saved marker');
  assert.equal(page.get('serviceCandidatePin').hidden, true);
  assert.equal(page.get('servicePointHint').hidden, true);
  assert.equal(page.map.markers.length, 3, 'two overlapping offers share one marker plus own point');
  const offerMarker = page.map.markers.find((marker) => !marker.options.icon);
  const popupLinks = offerMarker.popup.children.flatMap((item) => item.children)
    .filter((node) => node.className === 'service-popup-action');
  assert.equal(popupLinks.length, 2);
  assert.ok(popupLinks.every((link) => link.textContent === 'Открыть предложение'));
  const firstProposal = offerMarker.popup.children[0];
  assert.equal(firstProposal.children[0].className, 'service-popup-photo', 'first photo appears above title');
  assert.equal(firstProposal.children[1].textContent, '<First & proposal>', 'title is rendered as text');
  assert.equal(firstProposal.children.some((node) => node.textContent === '55.123, 37.456'), false,
    'coordinate-only addresses are suppressed');
  await firstProposal.children[0].trigger('error');
  assert.equal(firstProposal.children[0].hidden, true, 'broken photo hides the image block');
  const secondProposal = offerMarker.popup.children[1];
  assert.equal(secondProposal.children.some((node) => node.textContent === 'Mountain Base'), true,
    'meaningful addresses remain visible');
  assert.equal(secondProposal.children.some((node) => node.className === 'service-popup-photo'), false,
    'proposals without a photo have no empty photo block');
  assert.ok(popupLinks.every((button) => button.href === undefined), 'proposal actions stay on the authenticated API');
  assert.ok(calls.some((call) => call.path === '/api/service/map' && call.options.params.page === 1));
  const mapCalls = calls.filter((call) => call.path === '/api/service/map');
  assert.ok(mapCalls.every((call) => call.options.auth_token === 'token-secret'));
  assert.ok(mapCalls.every((call) => !JSON.stringify(call.options.params).includes('token-secret')));
  assert.ok(mapCalls.every((call) => ['south', 'west', 'north', 'east'].every((key) => key in call.options.params)));

  const ownBefore = page.map.markers.find((marker) => marker.options.icon);
  assert.equal(page.map.handlers.dblclick, undefined, 'double-click never saves a point');
  await page.get('serviceSetPoint').trigger('click');
  page.map.setView([1, 550], 12);
  await page.get('serviceSetPoint').trigger('click');
  const put = calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').at(-1);
  assert.deepEqual(put.options.json, { uuid: 'viewer-uuid', latitude: 1, longitude: -170 });
  assert.equal(put.options.auth_token, 'token-secret');
  assert.equal(page.get('mapStatus').textContent, 'Точка сохранена');
  assert.equal(page.get('serviceOwnPointInfo').textContent, 'Точка сохранена');
  assert.notEqual(page.map.markers.find((marker) => marker.options.icon), ownBefore);

  page.map.setView([7, 8], 13);
  await page.get('serviceSetPoint').trigger('click');
  await page.get('serviceSetPoint').trigger('click');
  const centerPut = calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').at(-1);
  assert.deepEqual(centerPut.options.json, { uuid: 'viewer-uuid', latitude: 7, longitude: 8 });
  const reopened = makePage('?service=on', async (url) => {
    const path = new URL(url).pathname;
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/profile') return { ok: true, status: 200, data: profilePoint || {} };
    if (path === '/api/service/map') return { ok: true, status: 200, data: { offers: [], next_page: null } };
    return { ok: true, data: {} };
  });
  await reopened.start();
  assert.equal(reopened.get('serviceCandidatePin').hidden, true, 'reopened offer map shows the saved point');
  assert.equal(reopened.get('serviceSetPoint').textContent, 'Изменить точку');
  assert.equal(reopened.get('serviceOwnPointInfo').textContent, 'Точка сохранена');

  const ownMarker = page.map.markers.find((marker) => marker.options.icon);
  failPut = true;
  page.map.setView([9, 10], 12);
  await page.get('serviceSetPoint').trigger('click');
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(page.map.markers.find((marker) => marker.options.icon), ownMarker);
  assert.equal(page.get('serviceCandidatePin').hidden, false, 'failed save keeps edit mode open');
  assert.equal(page.get('mapStatus').textContent, 'Не удалось сохранить точку. Повторите попытку.');

  let pendingCalls = 0;
  holdPut = {};
  page.map.setView([11, 12], 12);
  const savePromise = page.get('serviceSetPoint').trigger('click');
  await page.get('serviceCancelPoint').trigger('click');
  assert.equal(page.get('serviceCandidatePin').hidden, false, 'pending save cannot exit edit mode');
  pendingCalls = calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').length;
  page.map.setView([13, 14], 12);
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').length, pendingCalls);
  holdPut.resolve({ ok: true, status: 200, data: {} });
  await savePromise;
  holdPut = null;
  failPut = false;
  await page.get('serviceRemovePoint').trigger('click');
  const remove = calls.filter((call) => call.path === '/api/profile' && call.options.method === 'PUT').at(-1);
  assert.deepEqual(remove.options.json, { uuid: 'viewer-uuid', latitude: null, longitude: null });
  assert.equal(page.get('serviceCandidatePin').hidden, true, 'removing own point returns to no-point view mode');
  assert.equal(page.get('serviceSetPoint').textContent, 'Указать точку');
  assert.equal(page.get('serviceRemovePoint').hidden, true);
  page.map.getBounds = () => ({
    getSouth: () => -1,
    getWest: () => 170,
    getNorth: () => 1,
    getEast: () => 190,
  });
  await page.map.fire('moveend');
  const wrappedBounds = calls.filter((call) => call.path === '/api/service/map').at(-2).options.params;
  assert.equal(wrappedBounds.west, 170);
  assert.equal(wrappedBounds.east, -170);
  page.map.getBounds = () => ({
    getSouth: () => -100,
    getWest: () => -720,
    getNorth: () => 100,
    getEast: () => 720,
  });
  await page.map.fire('moveend');
  const worldBounds = calls.filter((call) => call.path === '/api/service/map').at(-2).options.params;
  assert.equal(worldBounds.south, -90);
  assert.equal(worldBounds.north, 90);
  assert.equal(worldBounds.west, -180);
  assert.equal(worldBounds.east, 180);

  const emptyPointWrites = [];
  let failEmptyPointWrite = true;
  const emptyPoint = makePage('?service=on', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/profile') {
      if (options.method === 'PUT') {
        emptyPointWrites.push(options.json);
        if (failEmptyPointWrite) return { ok: false, status: 500, data: {} };
      }
      return { ok: true, data: {} };
    }
    if (path === '/api/service/map') return { ok: true, status: 200, data: { offers: [], next_page: null } };
    return { ok: true, data: {} };
  });
  await emptyPoint.start();
  assert.equal(emptyPoint.get('serviceCandidatePin').hidden, true, 'absent point starts in view mode');
  assert.equal(emptyPoint.get('serviceSetPoint').textContent, 'Указать точку');
  await emptyPoint.get('serviceSetPoint').trigger('click');
  assert.equal(emptyPoint.get('serviceSetPoint').textContent, 'Сохранить точку');
  assert.equal(emptyPoint.get('serviceCancelPoint').hidden, false);
  await emptyPoint.get('serviceCancelPoint').trigger('click');
  assert.equal(emptyPoint.get('serviceCandidatePin').hidden, true);
  assert.equal(emptyPointWrites.length, 0, 'canceling an absent point performs no write');
  await emptyPoint.get('serviceSetPoint').trigger('click');
  await emptyPoint.get('serviceSetPoint').trigger('click');
  assert.equal(emptyPoint.get('serviceCandidatePin').hidden, false, 'failed save keeps absent point in edit mode');
  assert.equal(emptyPoint.get('serviceOwnPointInfo').textContent, 'Ваша точка ещё не указана.');
  failEmptyPointWrite = false;
  await emptyPoint.get('serviceSetPoint').trigger('click');
  assert.equal(emptyPoint.get('serviceCandidatePin').hidden, true, 'retry saves and exits edit mode');
  assert.equal(emptyPointWrites.length, 2);
}

async function missingSelectedTest() {
  let mapRequested = false;
  const page = makePage('?service=on&offer_sid=SERVICE0004', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/profile') return { ok: true, data: {} };
    if (path === '/api/service/map') {
      mapRequested = true;
      return {
        ok: true, status: 200,
        data: { offers: [], selected_offer: { offer_sid: 'SERVICE0004', title: 'No pin', address: 'Somewhere', location_missing: true }, next_page: null },
      };
    }
    return { ok: true, data: {} };
  });
  await page.start();
  assert.equal(mapRequested, true, 'missing own location must not block browsing');
  assert.match(page.get('serviceSelectedInfo').textContent, /No pin.*Somewhere.*не указано место/);
  assert.equal(page.map.markers.length, 0);
  assert.equal(page.get('serviceOfferAccordion').hidden, false, 'offer details remain available for a selected offer');
}

async function generalServiceMapTest() {
  const page = makePage('?service=on&auth_token=secret&mini_app=credential', async (url) => {
    const path = new URL(url).pathname;
    if (path === '/api/service/map') return { ok: true, status: 200, data: { offers: [], next_page: null } };
    if (path === '/api/profile') return { ok: true, status: 200, data: {} };
    return { ok: true, data: {} };
  });
  await page.start();
  assert.equal(page.get('serviceOfferAccordion').hidden, true, 'general map hides selected-offer details');
  await page.get('serviceShareMap').trigger('click');
  assert.equal(page.window.copiedText, 'https://map.test/offer/?service=on');
}

async function deniedRefreshClearsMarkersTest() {
  let deny = false;
  const page = makePage('?service=on&offer_sid=SERVICE0001', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/service/map') {
      if (deny) return { ok: false, status: 403, data: {} };
      return {
        ok: true, status: 200,
        data: { offers: [offer('SERVICE0001', 'First', 2, 3)],
          selected_offer: offer('SERVICE0001', 'First', 2, 3), next_page: null },
      };
    }
    return { ok: true, data: {} };
  });
  await page.start();
  assert.equal(page.map.markers.length, 2);
  deny = true;
  await page.map.fire('moveend');
  assert.equal(page.map.markers.length, 1, 'only the own point remains after denied refresh');
  assert.equal(page.get('serviceSelectedInfo').textContent, '');
  assert.equal(page.get('serviceCandidatePin').hidden, true, 'catalogue denial hides the candidate pin');
  assert.equal(page.get('serviceSetPoint').hidden, true, 'catalogue denial hides save action');
}

async function unavailableMapTest() {
  let puts = 0;
  const page = makePage('?service=on', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/profile' && options.method === 'PUT') {
      puts += 1;
      return { ok: true, data: {} };
    }
    if (path === '/api/profile') return { ok: true, data: {} };
    if (path === '/api/service/map') return { ok: true, data: { offers: [], next_page: null } };
    return { ok: true, data: {} };
  }, true);
  await page.start();
  assert.equal(page.get('serviceSetPoint').disabled, true);
  assert.equal(page.get('serviceSetPoint').hidden, true);
  assert.equal(page.get('serviceCandidatePin').hidden, true);
  assert.match(page.get('mapStatus').textContent, /Карта недоступна/);
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(puts, 0);
  assert.equal(page.get('map').children.length, 0, 'no map must not render a fake marker list');
}

async function profileDenialHidesCandidateTest() {
  let puts = 0;
  const unauthenticated = makePage('?service=on', async (url) => {
    const path = new URL(url).pathname;
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/service/map') return { ok: true, status: 200, data: { offers: [], next_page: null } };
    return { ok: true, data: {} };
  });
  unauthenticated.window.check_auth = async () => null;
  await unauthenticated.start();
  assert.equal(unauthenticated.get('serviceCandidatePin').hidden, true, 'unauthenticated map has no candidate pin');
  assert.equal(unauthenticated.get('serviceSetPoint').hidden, true);

  const deniedProfile = makePage('?service=on', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/profile') return { ok: false, status: 403, data: {} };
    if (path === '/api/service/map') return { ok: true, status: 200, data: { offers: [], next_page: null } };
    return { ok: true, data: {} };
  });
  await deniedProfile.start();
  assert.equal(deniedProfile.get('serviceCandidatePin').hidden, true, 'profile denial hides candidate despite local token');
  assert.equal(deniedProfile.get('serviceSetPoint').hidden, true);
  assert.equal(deniedProfile.get('serviceCancelPoint').hidden, true);
  assert.equal(deniedProfile.get('serviceRemovePoint').hidden, true);
  assert.equal(deniedProfile.get('servicePointHint').hidden, true);
  await deniedProfile.get('serviceSetPoint').trigger('click');
  assert.equal(puts, 0);

  const deniedWrite = makePage('?service=on', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/profile' && options.method === 'PUT') {
      puts += 1;
      return { ok: false, status: 401, data: {} };
    }
    if (path === '/api/profile') return { ok: true, status: 200, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/service/map') return { ok: true, status: 200, data: { offers: [], next_page: null } };
    return { ok: true, data: {} };
  });
  await deniedWrite.start();
  const ownMarker = deniedWrite.map.markers.find((marker) => marker.options.icon);
  await deniedWrite.get('serviceSetPoint').trigger('click');
  await deniedWrite.get('serviceSetPoint').trigger('click');
  assert.equal(puts, 1);
  assert.equal(deniedWrite.map.markers.find((marker) => marker.options.icon), ownMarker,
    'forbidden write retains the last acknowledged profile marker');
  assert.equal(deniedWrite.get('serviceCandidatePin').hidden, true);
  assert.equal(deniedWrite.get('serviceSetPoint').hidden, true);
  assert.equal(deniedWrite.get('serviceCancelPoint').hidden, true);
  assert.equal(deniedWrite.get('serviceRemovePoint').hidden, true);
  assert.equal(deniedWrite.get('servicePointHint').hidden, true);
  await deniedWrite.get('serviceSetPoint').trigger('click');
  assert.equal(puts, 1, 'denied write cannot be submitted again');
}

async function rentalRegressionTest() {
  const paths = [];
  const page = makePage('?rental_query=tent&rental_uuid=rent-1&lat_south=1&auth_token=private&user_uuid=private-user', async (url) => {
    const path = new URL(url).pathname;
    paths.push(path);
    if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
    if (path === '/api/rental/search/') return { ok: true, data: { offers: [] } };
    if (path === '/api/user/points/') return { ok: true, data: { points: [] } };
    return { ok: true, data: {} };
  });
  await page.start();
  assert.equal(page.get('filterForm').hidden, true, 'rental filters are behind the map menu');
  assert.equal(page.get('listPane').hidden, true, 'rental results are behind the map menu');
  assert.equal(page.get('map').parentNode.parentNode.style.height, '700px', 'rental map fills the available viewport');
  await page.get('mapMenuButton').trigger('click');
  assert.equal(page.get('filterForm').hidden, false);
  assert.equal(page.get('listPane').hidden, false);
  await page.get('serviceShareMap').trigger('click');
  assert.equal(page.window.copiedText, 'https://map.test/offer/?rental_query=tent&rental_uuid=rent-1&lat_south=1',
    'rental share keeps safe selectors and strips credentials');
  assert.ok(paths.includes('/api/rental/search/'));
  assert.ok(paths.includes('/api/user/points/'));
  assert.ok(!paths.includes('/api/service/map'));
  assert.equal(page.map.options.doubleClickZoom, true);
}

function participantRoster(executor = false, hasPoint = false) {
  const participants = [
    { id: 1, uuid: 'owner-uuid', first_name: 'Исполнитель', gender: '', is_executor: true, is_viewer: executor },
    { id: 2, uuid: 'viewer-uuid', first_name: 'Заявитель', gender: 'm', photo: 'https://img.test/viewer.jpg', is_executor: false, is_viewer: !executor },
    { id: 3, uuid: 'peer-uuid', first_name: 'Другой', gender: '', is_executor: false, is_viewer: false },
  ];
  if (hasPoint) {
    const point = { latitude: 0, longitude: 0 };
    participants[executor ? 0 : 1].meeting_point = point;
    participants[2].meeting_point = point;
  }
  return {
    offer: { offer_sid: 'SERVICE0001', title: 'Пункт помощи', address: 'Невский проспект', latitude: 0, longitude: 0 },
    participants,
    links: [],
    viewer_is_executor: executor,
    viewer_has_point: hasPoint,
  };
}

async function participantsModeTest() {
  const calls = [];
  let published = false;
  let failPut = false;
  let failDelete = false;
  let deny = false;
  let failNextRosterBeforeWrite = false;
  let failParticipantReads = 0;
  let holdPut = null;
  let failNextRosterAfterDelete = false;
  let heldGet = null;
  const page = makePage('?service=on&participants=on&offer_sid=SERVICE0001', async (url, options = {}) => {
    const path = new URL(url).pathname;
    calls.push({ path, options });
    if (path === '/api/service/participants') {
      if (failNextRosterBeforeWrite) {
        failNextRosterBeforeWrite = false;
        return { ok: false, status: 500, data: {} };
      }
      if (failNextRosterAfterDelete) {
        failNextRosterAfterDelete = false;
        return { ok: false, status: 500, data: {} };
      }
      if (failParticipantReads) {
        failParticipantReads -= 1;
        return { ok: false, status: 500, data: {} };
      }
      if (heldGet) {
        const pending = heldGet;
        heldGet = null;
        return new Promise((resolve) => { pending.resolve = resolve; });
      }
      if (deny) return { ok: false, status: 403, data: {} };
      const roster = participantRoster(false, published);
      if (published) {
        roster.participants[1].meeting_point = { latitude: 0, longitude: 0 };
        roster.participants[2].meeting_point = { latitude: 0, longitude: 0 };
      }
      return { ok: true, status: 200, data: roster };
    }
    if (path === '/api/service/participant-point') {
      if (options.method === 'PUT') {
        if (failPut) return { ok: false, status: 500, data: {} };
        published = true;
        if (holdPut) {
          const pending = holdPut;
          holdPut = null;
          return new Promise((resolve) => { pending.resolve = resolve; });
        }
        return { ok: true, status: 200, data: { point: options.json } };
      }
      if (options.method === 'DELETE') {
        if (failDelete) return { ok: false, status: 500, data: {} };
        published = false;
        failNextRosterAfterDelete = true;
        return { ok: true, status: 200, data: { point: null } };
      }
    }
    return { ok: false, status: 500, data: {} };
  });
  await page.start();
  assert.equal(page.get('serviceControls').hidden, true, 'participant panels stay closed by default');
  await page.get('mapMenuButton').trigger('click');
  assert.equal(page.get('serviceControls').hidden, false, 'top-left menu opens participant panels');
  await page.get('mapMenuButton').trigger('click');
  assert.equal(page.get('serviceControls').hidden, true);
  await page.get('serviceShareMap').trigger('click');
  assert.equal(page.window.copiedText, 'https://map.test/offer/?service=on&participants=on&offer_sid=SERVICE0001');
  assert.equal(page.get('serviceCandidatePin').hidden, true, 'empty participant point starts in view mode');
  assert.equal(page.get('serviceSetPoint').textContent, 'Указать место встречи');
  assert.equal(page.get('servicePointHint').hidden, true);
  const noPointWrites = calls.filter((call) => call.path === '/api/service/participant-point').length;
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(page.get('serviceSetPoint').textContent, 'Сохранить место встречи');
  assert.equal(page.get('serviceCandidatePin').hidden, false);
  assert.equal(page.get('serviceCancelPoint').hidden, false);
  await page.get('serviceCancelPoint').trigger('click');
  assert.equal(page.get('serviceSetPoint').textContent, 'Указать место встречи');
  assert.equal(page.get('serviceCandidatePin').hidden, true);
  assert.equal(calls.filter((call) => call.path === '/api/service/participant-point').length, noPointWrites,
    'absent-point edit and cancel do not write');
  await page.get('serviceSetPoint').trigger('click');
  const panelCenter = Object.assign({}, page.map.center);
  const panelZoom = page.map.zoom;
  const panelCalls = calls.length;
  assert.equal(page.get('serviceControlsBody').hidden, true, 'participant controls start collapsed');
  assert.equal(page.get('serviceControlsBody').hidden, true);
  assert.equal(page.get('serviceControlsToggle').textContent, 'Точка встречи/отправления');
  assert.equal(page.get('serviceControlsToggle').attributes['aria-expanded'], 'false');
  assert.equal(page.get('serviceSearch').hidden, true, 'search starts hidden in the collapsed panel body');
  assert.deepEqual(page.map.center, panelCenter);
  assert.equal(page.map.zoom, panelZoom);
  assert.equal(calls.length, panelCalls, 'collapsing participant controls does not call APIs');
  assert.ok(page.window.location.href.includes('participants=on'));
  assert.deepEqual(calls.map((call) => call.path), ['/api/profile', '/api/service/participants']);
  assert.ok(calls[0].options.auth_token === 'token-secret');
  assert.equal(page.map.markers.length, 1, 'no-point viewer sees offer marker only');
  assert.equal(page.get('serviceGraphLink').hidden, false, 'authorized participant roster exposes its Connections link');
  assert.equal(page.get('serviceGraphLink').href, 'https://d3.doverabot.ru/?service_offer_sid=SERVICE0001');
  const callsBeforeNavigationCheck = calls.length;
  assert.match(fs.readFileSync('frontend/rent_map/index.html', 'utf8'), /id="serviceAllOffers" href="\/offer\/\?service=on">Все предложения/);
  assert.doesNotMatch(page.get('serviceGraphLink').href, /auth|token|uuid=/i);
  assert.equal(calls.length, callsBeforeNavigationCheck, 'navigation links need no API preparation');
  assert.equal(page.get('servicePointHint').hidden, false, 'point instruction appears for an editable empty point');
  assert.equal(page.get('serviceOwnPointInfo').textContent, 'Ваша точка ещё не указана.');
  assert.equal(page.get('map').parentNode.parentNode.style.height, '700px');
  assert.equal(page.map.invalidateSizeCalls.length, 1);
  const serviceCss = fs.readFileSync('frontend/rent_map/style.css', 'utf8');
  const serviceHtml = fs.readFileSync('frontend/rent_map/index.html', 'utf8');
  assert.match(serviceHtml, /id="serviceShareMap"[^>]*aria-label="Скопировать ссылку на карту"/);
  assert.match(serviceHtml, /<section class="service-accordion" id="serviceOfferAccordion">[\s\S]*id="serviceOfferToggle"/);
  assert.match(serviceHtml, /<div class="service-map-area">[\s\S]*id="serviceCandidatePin"[\s\S]*id="map"/);
  assert.match(serviceHtml, /id="serviceControlsToggle"[^>]*aria-controls="serviceControlsBody">Моё место[\s\S]*id="serviceControlsBody"[\s\S]*id="serviceSetPoint"[\s\S]*id="servicePointHint"[\s\S]*id="serviceParticipantNotice"/);
  assert.match(serviceHtml, /id="serviceCancelPoint"[^>]*>Отменить изменение<\/button>/);
  assert.match(serviceHtml, /id="serviceOfferToggle"[^>]*aria-controls="serviceOfferBody">Место предложения[\s\S]*id="serviceOfferBody"[\s\S]*id="serviceSelectedInfo"[\s\S]*id="serviceAllOffers" href="\/offer\/\?service=on"/);
  assert.match(serviceHtml, /id="serviceSearchToggle"[^>]*aria-controls="serviceSearch"[^>]*>Поиск участников[\s\S]*id="serviceSearch"/);
  assert.match(serviceCss, /\.service-candidate-pin\s*\{[^}]*pointer-events:\s*none;/s);
  assert.match(serviceCss, /\.service-mode \.rent-app\s*\{[^}]*grid-template-rows:\s*1fr/s);
  assert.match(serviceCss, /\.service-mode \.workspace,[\s\S]*?height:\s*100%;\s*min-height:\s*0;/);
  assert.doesNotMatch(serviceCss, /\.service-mode[\s\S]{0,500}min-height:\s*calc\(100vh\s*-\s*72px\)/);
  assert.match(serviceCss, /\.service-mode \.topbar,[\s\S]*?display:\s*none;/);
  assert.match(serviceCss, /\.service-mode\s*\{[^}]*overflow:\s*hidden;/s, 'service mode prevents document scrolling');
  assert.match(serviceCss, /\.service-controls\s*\{[^}]*position:\s*absolute;[^}]*max-height:\s*min\(34dvh/s);
  assert.match(serviceCss, /\.service-mode \.service-map-area\s*\{[^}]*flex:\s*1 1 0;[^}]*min-height:\s*0;/s, 'map gets remaining space below controls');
  assert.match(serviceCss, /\.service-map-area\s*\{[^}]*position:\s*absolute;[^}]*inset:\s*0;/, 'map area fills the map pane');
  assert.match(serviceCss, /\.map-pane \.leaflet-control-zoom a \{[^}]*width:\s*44px;[^}]*height:\s*44px;/, 'zoom targets meet touch size');
  assert.match(serviceCss, /\.rental-map-mode \.rent-app \{[^}]*height:\s*100dvh;/, 'rental map uses available viewport');
  assert.match(serviceCss, /\.profile-point-menu \{[^}]*position:\s*fixed;[^}]*max-height:\s*min\(28dvh/, 'personal menu stays above map center');
  assert.match(serviceHtml, /id="mapMenuButton"[^>]*aria-label="Открыть меню карты"/);
  assert.match(serviceHtml, /id="serviceShareMap"[^>]*aria-label="Скопировать ссылку на карту"/);
  assert.match(serviceCss, /\.service-map-links\s*\{[^}]*position:\s*absolute;[^}]*right:/s, 'share control stays in the top-right corner');
  assert.match(serviceCss, /\.service-accordion\s*\{[^}]*display:\s*flex;[^}]*min-height:\s*0;/s);
  assert.match(serviceCss, /\.service-accordion-toggle\s*\{[^}]*flex:\s*0 0 auto;/s);
  assert.match(serviceCss, /\.service-accordion-body\s*\{[^}]*flex:\s*1 1 auto;[^}]*min-height:\s*0;[^}]*overflow-y:\s*auto;/s,
    'expanded section scrolls within the panel');
  const initialApiCalls = calls.length;
  page.map.driftOnInvalidate = true;
  const initialCenter = Object.assign({}, page.map.center);
  const initialZoom = page.map.zoom;
  page.window.visualViewport.height = 540;
  await page.window.visualViewport.fire('resize');
  assert.equal(page.get('map').parentNode.parentNode.style.height, '540px');
  assert.deepEqual(page.map.invalidateSizeCalls.at(-1), { pan: false });
  assert.deepEqual(page.map.center, initialCenter, 'participant map restores its geographic center after viewport resize');
  assert.equal(page.map.zoom, initialZoom, 'participant map keeps zoom after viewport resize');
  assert.equal(calls.length, initialApiCalls, 'viewport resize does not reload participant data');
  page.window.innerHeight = 620;
  page.window.visualViewport.height = 620;
  await page.window.fire('resize');
  assert.equal(page.get('map').parentNode.parentNode.style.height, '620px');
  assert.equal(page.map.invalidateSizeCalls.length, 3, 'layout resize invalidates map after updating its height');
  assert.equal(calls.length, initialApiCalls, 'layout resize does not reload participant data');
  page.get('map').parentNode.parentNode.top = 40;
  page.window.visualViewport.offsetTop = 15;
  page.window.visualViewport.height = 600;
  await page.window.visualViewport.fire('scroll');
  assert.equal(page.get('map').parentNode.parentNode.style.height, '575px', 'map pane follows viewport-relative sizing');
  assert.equal(page.map.invalidateSizeCalls.length, 4, 'visual viewport offset changes invalidate after sizing');
  assert.equal(calls.length, initialApiCalls, 'viewport offset changes do not reload participant data');
  page.map.driftOnInvalidate = false;
  assert.equal(page.get('serviceParticipantNotice').hidden, false);
  assert.equal(page.get('serviceParticipantNoticeText').textContent,
    'Чтобы увидеть точки участников, укажите удобное место встречи или отправления: двигайте карту под пином и нажмите «Сохранить точку». Точку увидят исполнитель и подтверждённые участники этого предложения.');
  await page.get('serviceNoticeClose').trigger('click');
  assert.equal(page.get('serviceParticipantNotice').hidden, true);
  await page.window.fire('focus');
  assert.equal(page.get('serviceParticipantNotice').hidden, true, 'closed notice stays closed after roster refresh');
  assert.equal(page.get('serviceControlsBody').hidden, true, 'roster refresh preserves collapsed panel');
  assert.equal(calls.filter((call) => call.path === '/api/service/participant-point').length, 0,
    'closing the notice does not save anything');
  assert.equal(page.get('servicePointHint').hidden, false, 'instruction is visible while an unsaved point is editable');
  assert.equal(page.get('serviceParticipantNotice').hidden, true, 'panel controls do not reopen the notice');
  await page.get('serviceNoticeClose').trigger('click');

  const writesBeforePreflightFailure = calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').length;
  failNextRosterBeforeWrite = true;
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').length,
    writesBeforePreflightFailure, 'failed preflight does not send a point write');
  assert.equal(page.get('serviceCandidatePin').hidden, false, 'failed preflight restores the active edit');
  assert.equal(page.get('serviceSetPoint').textContent, 'Сохранить место встречи');

  await page.get('serviceSetPoint').trigger('click');
  assert.equal(page.get('serviceCandidatePin').hidden, true, 'successful participant save hides the candidate pin');
  assert.equal(page.get('serviceSetPoint').textContent, 'Изменить место встречи');
  assert.equal(page.get('serviceRemovePoint').hidden, false);
  assert.equal(page.get('serviceControlsBody').hidden, true, 'saving preserves collapsed panel state');
  const reopened = makePage('?service=on&participants=on&offer_sid=SERVICE0001', async () => ({
    ok: true, status: 200, data: participantRoster(false, true)
  }));
  await reopened.start();
  assert.equal(reopened.get('serviceCandidatePin').hidden, true, 'reopened participant map shows the saved point');
  assert.equal(reopened.get('serviceSetPoint').textContent, 'Изменить место встречи');
  assert.equal(reopened.get('serviceCancelPoint').hidden, true, 'saved-point view does not show Cancel');
  let write = calls.find((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT');
  assert.deepEqual(write.options.json, { offer_sid: 'SERVICE0001', latitude: 0, longitude: 0 });
  assert.equal(page.get('serviceParticipantNotice').hidden, true, 'publishing hides the no-point notice');
  assert.equal(write.options.auth_token, 'token-secret');
  assert.equal(calls.some((call) => ['/api/service/map', '/api/user/points/'].includes(call.path)), false);
  assert.ok(calls.some((call) => call.path === '/api/profile'), 'profile point loads independently of meeting point');
  assert.equal(page.map.markers.length, 2, 'offer marker stays distinct; overlapping participant points share a marker');
  const participantMarker = page.map.markers.find((marker) => marker.options.icon.className.includes('service-participant-point'));
  assert.ok(participantMarker.options.icon.className.includes('service-gender-m'));
  const avatar = participantMarker.options.icon.html;
  const avatarImage = avatar.children[0];
  const avatarFallback = avatar.children[1];
  assert.equal(avatarImage.src, 'https://img.test/viewer.jpg');
  assert.equal(avatarImage.hidden, false);
  await avatarImage.trigger('error');
  assert.equal(avatarImage.hidden, true);
  assert.equal(avatarFallback.hidden, false);
  assert.equal(avatarFallback.textContent, 'З');
  assert.match(participantMarker.popup.children[0].children[1].textContent, /Подтверждённый участник · Мужчина/);
  assert.ok(participantMarker.options.title.includes('Другой'));

  assert.equal(page.map.handlers.dblclick, undefined, 'participant double-click does not write');
  const writesBeforeCancel = calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').length;
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(page.get('serviceCandidatePin').hidden, false, 'saved participant point enters edit state');
  assert.equal(page.get('serviceCancelPoint').hidden, false);
  page.map.setView([11, 22], 12);
  await page.get('serviceCancelPoint').trigger('click');
  assert.equal(calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').length,
    writesBeforeCancel, 'cancel preserves the saved participant point without writing');
  assert.equal(page.get('serviceCandidatePin').hidden, true);
  assert.equal(page.get('serviceControlsBody').hidden, true, 'cancel preserves collapsed panel state');
  page.map.setView([12, 34], 12);
  await page.get('serviceSetPoint').trigger('click');
  const beforeRefreshWrites = calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').length;
  await page.window.fire('focus');
  assert.equal(page.get('serviceCandidatePin').hidden, false, 'roster refresh preserves an active edit');
  assert.equal(calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').length,
    beforeRefreshWrites, 'roster refresh does not save an edited center');
  await page.get('serviceSetPoint').trigger('click');
  write = calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').at(-1);
  assert.deepEqual(write.options.json, { offer_sid: 'SERVICE0001', latitude: 12, longitude: 34 });

  const pendingWrite = {};
  holdPut = pendingWrite;
  page.map.setView([14, 36], 12);
  await page.get('serviceSetPoint').trigger('click');
  const firstSave = page.get('serviceSetPoint').trigger('click');
  while (!pendingWrite.resolve) await new Promise((resolve) => setTimeout(resolve, 0));
  const writeCount = calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').length;
  await page.get('serviceCancelPoint').trigger('click');
  assert.equal(page.get('serviceCandidatePin').hidden, false, 'pending participant save cannot exit edit mode');
  page.map.setView([15, 37], 12);
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'PUT').length,
    writeCount, 'overlapping saves are serialized');
  failParticipantReads = 2;
  await page.window.fire('focus');
  assert.equal(page.get('serviceSetPoint').hidden, true, 'failed concurrent roster read hides stale controls');
  pendingWrite.resolve({ ok: true, status: 200, data: {} });
  await firstSave;
  assert.equal(page.get('serviceCandidatePin').hidden, true, 'acknowledged write restores saved-point view after roster failures');
  assert.equal(page.get('serviceSetPoint').textContent, 'Изменить место встречи');
  assert.equal(page.get('serviceOwnPointInfo').textContent, 'Точка сохранена');
  assert.equal(page.get('mapStatus').textContent, 'Точка сохранена, но не удалось обновить участников.');

  failPut = true;
  page.map.setView([13, 35], 12);
  await page.get('serviceSetPoint').trigger('click');
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(page.get('mapStatus').textContent, 'Не удалось сохранить точку. Повторите попытку.');
  assert.equal(page.get('serviceCandidatePin').hidden, false, 'failed participant save keeps edit state');
  assert.equal(page.map.markers.length, 2, 'failed save keeps last confirmed participant map');
  failPut = false;
  assert.equal(page.get('serviceRemovePoint').hidden, true, 'delete is unavailable during point editing');
  await page.get('serviceCancelPoint').trigger('click');

  failDelete = true;
  await page.get('serviceRemovePoint').trigger('click');
  assert.equal(page.get('mapStatus').textContent, 'Не удалось убрать точку. Повторите попытку.');
  assert.equal(page.map.markers.length, 2, 'failed delete keeps last confirmed participant map');
  failDelete = false;
  await page.get('serviceRemovePoint').trigger('click');
  const removePoint = calls.filter((call) => call.path === '/api/service/participant-point' && call.options.method === 'DELETE').at(-1);
  assert.deepEqual(removePoint.options.json, { offer_sid: 'SERVICE0001' });
  assert.equal(page.get('mapStatus').textContent, 'Точка удалена, но не удалось обновить участников.');
  assert.equal(page.map.markers.length, 1, 'delete clears peer points to preserve location privacy and retains the offer pin');
  assert.equal(page.get('serviceControlsBody').hidden, true, 'delete preserves collapsed panel state');

  const getCallsBeforeFocus = calls.filter((call) => call.path === '/api/service/participants').length;
  await page.window.fire('focus');
  assert.equal(calls.filter((call) => call.path === '/api/service/participants').length, getCallsBeforeFocus + 1);
  page.document.visibilityState = 'visible';
  await page.documentEvents.visibilitychange();
  assert.equal(calls.filter((call) => call.path === '/api/service/participants').length, getCallsBeforeFocus + 2);

  const pendingRoster = {};
  heldGet = pendingRoster;
  const stale = page.window.fire('focus');
  while (!pendingRoster.resolve) await new Promise((resolve) => setTimeout(resolve, 0));
  deny = true;
  await page.window.fire('focus');
  assert.equal(page.map.markers.length, 0, 'denied refresh clears offer and participant pins');
  assert.equal(page.get('serviceGraphLink').hidden, true, 'denial hides participant connections');
  assert.equal(page.get('serviceSelectedInfo').textContent, '');
  assert.equal(page.get('serviceOwnPointInfo').textContent, '', 'denial clears participant own-point status');
  assert.equal(page.get('serviceSetPoint').disabled, true);
  assert.equal(page.map.closedPopup, true);
  pendingRoster.resolve({ ok: true, status: 200, data: participantRoster(false, true) });
  await stale;
  assert.equal(page.map.markers.length, 0, 'older successful roster cannot replace a newer denial');
  const callsBeforeExpand = calls.length;
  const centerBeforeExpand = Object.assign({}, page.map.center);
  const zoomBeforeExpand = page.map.zoom;
  await page.get('serviceControlsToggle').trigger('click');
  assert.equal(page.get('serviceControlsBody').hidden, false, 'panel can be expanded again');
  assert.equal(calls.length, callsBeforeExpand, 'panel expansion has no API side effect');
  assert.deepEqual(page.map.center, centerBeforeExpand);
  assert.equal(page.map.zoom, zoomBeforeExpand);
}

function searchableRoster() {
  const roster = participantRoster(false, true);
  roster.participants = [
    { id: 1, uuid: 'viewer-uuid', first_name: 'Алексей', username: 'User+Tag', aliases: ['A.B'], is_viewer: true,
      meeting_point: { latitude: 12, longitude: 34 } },
    { id: 2, uuid: 'peer-uuid', first_name: 'Мария', username: 'peer', is_viewer: false,
      meeting_point: { latitude: 12, longitude: 34 } },
    { id: 3, uuid: 'no-point-uuid', first_name: 'No GPS', username: 'lost.person', is_viewer: false },
    { id: 4, uuid: 'peer-uuid', first_name: 'Duplicate', aliases: ['Dupe Match'], is_viewer: false, meeting_point: { latitude: 12, longitude: 34 } },
  ];
  for (let index = 0; index < 12; index += 1) {
    roster.participants.push({ id: 'cap-' + index, uuid: 'cap-uuid-' + index,
      first_name: 'Cap person ' + index, is_viewer: false, meeting_point: { latitude: 12, longitude: 34 } });
  }
  return roster;
}

async function participantSearchTest() {
  const calls = [];
  let deny = false;
  let fail = false;
  let currentRoster = searchableRoster();
  const page = makePage('?service=on&participants=on&offer_sid=SERVICE0001', async (url, options = {}) => {
    const path = new URL(url).pathname;
    calls.push({ path, options });
    if (path !== '/api/service/participants') return { ok: false, status: 500, data: {} };
    if (fail) return { ok: false, status: 500, data: {} };
    if (deny) return { ok: false, status: 403, data: {} };
    return { ok: true, status: 200, data: currentRoster };
  });
  await page.start();
  assert.equal(page.get('serviceSearch').hidden, true, 'participant search starts closed');
  assert.equal(page.get('serviceSearchToggle').hidden, false);
  assert.equal(page.get('serviceSearchToggle').attributes['aria-expanded'], 'false');
  assert.equal(page.get('serviceSearchInput').placeholder, 'Поиск среди загруженных');
  assert.equal(page.get('serviceControlsBody').hidden, true, 'own-place accordion starts collapsed');
  assert.equal(page.get('serviceOfferBody').hidden, true, 'offer accordion starts closed');
  await page.get('serviceOfferToggle').trigger('click');
  assert.equal(page.get('serviceOfferBody').hidden, false, 'offer accordion opens independently');
  assert.equal(page.get('serviceControlsBody').hidden, true);
  await page.get('serviceOfferToggle').trigger('click');
  assert.equal(page.get('serviceOfferBody').hidden, true);
  assert.equal(page.map.markers.length, 2, 'only the offer and existing co-located participant marker are rendered');
  const callsBeforeSearch = calls.length;
  await page.get('serviceSearchToggle').trigger('click');
  assert.equal(page.get('serviceSearch').hidden, false);
  assert.equal(page.get('serviceSearchToggle').attributes['aria-expanded'], 'true');
  assert.equal(page.get('serviceControlsBody').hidden, true, 'opening search preserves own-place collapse state');
  assert.equal(page.get('serviceSearchInput').focused, true);
  assert.equal(calls.length, callsBeforeSearch, 'opening search makes no API calls');

  const input = page.get('serviceSearchInput');
  input.value = 'USER+TAG';
  await input.trigger('input');
  assert.equal(page.get('serviceSearchResults').children.length, 1, 'username match is case-insensitive');
  assert.match(page.get('serviceSearchResults').children[0].textContent, /Алексей/);
  await page.get('serviceSearchResults').children[0].trigger('click');
  assert.equal(page.map.panToCalls.length, 1);
  assert.deepEqual(page.map.panToCalls[0], { lat: 12, lng: 34 });
  assert.equal(page.map.openedPopup.children.filter((row) => row.className.includes('is-search-selected')).length, 1);
  assert.equal(page.map.openedPopup.children[0].className.includes('is-search-selected'), true);

  input.value = 'a.b';
  await input.trigger('input');
  assert.equal(page.get('serviceSearchResults').children.length, 1, 'punctuation is matched literally');
  await page.get('serviceSearchResults').children[0].trigger('click');
  assert.equal(page.map.openedPopup.children[0].className.includes('is-search-selected'), true);

  input.value = 'dupe';
  await input.trigger('input');
  assert.equal(page.get('serviceSearchResults').children.length, 1, 'duplicate stable IDs produce one row');
  assert.equal(page.get('serviceSearchResults').children[0].textContent, 'Мария');
  await page.get('serviceSearchResults').children[0].trigger('click');
  assert.equal(page.map.openedPopup.children.length, 15, 'co-located people keep their grouped popup');
  assert.equal(page.map.openedPopup.children.filter((row) => row.className.includes('is-search-selected')).length, 2);
  assert.equal(page.map.openedPopup.children[1].className.includes('is-search-selected'), true);

  input.value = 'lost.person';
  await input.trigger('input');
  assert.equal(page.get('serviceSearchResults').children.length, 0, 'unlocated participants are excluded');
  assert.match(page.get('serviceSearchStatus').textContent, /Не найдено/);

  input.value = 'cap';
  await input.trigger('input');
  assert.equal(page.get('serviceSearchResults').children.length, 10, 'results are capped at ten');
  const cameraBeforeClear = page.map.getCenter();
  await page.get('serviceSearchClear').trigger('click');
  assert.equal(input.value, '');
  assert.equal(page.get('serviceSearchResults').children.length, 0);
  assert.equal(page.map.openedPopup, null);
  assert.deepEqual(page.map.getCenter(), cameraBeforeClear, 'clear keeps the camera position');

  input.value = 'peer';
  await input.trigger('input');
  await page.get('serviceSearchResults').children[0].trigger('click');
  assert.ok(page.map.openedPopup);
  input.value = '';
  await input.trigger('input');
  assert.equal(page.get('serviceSearchResults').children.length, 0, 'native empty input clears results');
  assert.equal(page.map.openedPopup, null, 'native empty input clears popup selection');
  assert.equal(calls.length, callsBeforeSearch, 'typing, selecting, clearing and marker pan make no API calls');
  assert.equal(calls.some((call) => call.path === '/api/service/participant-point'), false);

  input.value = 'peer';
  await input.trigger('input');
  await page.get('serviceSearchResults').children[0].trigger('click');
  currentRoster = Object.assign({}, searchableRoster(), {
    participants: [{ id: 'new-id', uuid: 'new-uuid', first_name: 'New person', username: 'peer-new', is_viewer: true, meeting_point: { latitude: 1, longitude: 2 } }],
  });
  await page.window.fire('focus');
  assert.equal(page.map.openedPopup, null, 'refresh clears old selection');
  assert.equal(page.get('serviceSearchResults').children.length, 1, 'refresh searches only its replacement roster');
  assert.equal(page.get('serviceSearchResults').children[0].textContent, 'New person');
  assert.equal(page.get('serviceSearchResults').children[0].attributes['aria-pressed'], 'false');
  assert.equal(calls.length, callsBeforeSearch + 1, 'only the explicit roster refresh fetches data');

  currentRoster = Object.assign({}, searchableRoster(), { participants: [] });
  await page.window.fire('focus');
  assert.equal(input.value, '', 'empty roster clears the active query');
  assert.equal(page.get('serviceSearchResults').children.length, 0, 'empty roster clears result source');
  assert.equal(page.get('serviceSearchStatus').textContent, '');
  assert.equal(page.map.openedPopup, null);

  input.value = 'peer';
  await input.trigger('input');
  fail = true;
  await page.window.fire('focus');
  assert.equal(input.value, '', 'failed refresh clears the stale query');
  assert.equal(page.get('serviceSearchResults').children.length, 0, 'failed refresh drops stale results');
  assert.equal(page.map.openedPopup, null);

  deny = true;
  fail = false;
  input.value = 'peer';
  await input.trigger('input');
  await page.window.fire('focus');
  assert.equal(input.value, '', 'denial clears the active search');
  assert.equal(page.get('serviceSearchResults').children.length, 0, 'denial clears stale results');
  assert.equal(page.get('serviceSearchStatus').textContent, '');
  assert.equal(page.map.openedPopup, null);
  assert.equal(calls.filter((call) => call.path === '/api/service/participant-point').length, 0);
  const centerBeforeClose = page.map.getCenter();
  await page.get('serviceSearch').trigger('keydown', { key: 'Escape' });
  assert.equal(page.get('serviceSearch').hidden, true, 'Escape closes search');
  assert.equal(page.get('serviceSearchToggle').attributes['aria-expanded'], 'false');
  assert.equal(page.get('serviceSearchToggle').attributes['aria-label'], 'Поиск участников');
  assert.equal(input.value, '', 'closing search clears its query');
  assert.deepEqual(page.map.getCenter(), centerBeforeClose, 'closing search keeps map center');
  assert.equal(calls.length, callsBeforeSearch + 4, 'only explicit roster refreshes make API calls');
}

async function participantOwnerControlsTest() {
  let ownerHasBooking = false;
  let failRefreshAfterDelete = false;
  let deleteRequest;
  const page = makePage('?service=on&participants=on&offer_sid=SERVICE0001', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/service/participant-point' && options.method === 'DELETE') {
      deleteRequest = options.json;
      ownerHasBooking = false;
      failRefreshAfterDelete = true;
      return { ok: true, status: 200, data: { point: null } };
    }
    if (path !== '/api/service/participants') return { ok: false, status: 500, data: {} };
    if (failRefreshAfterDelete) {
      failRefreshAfterDelete = false;
      return { ok: false, status: 500, data: {} };
    }
    const roster = participantRoster(true, ownerHasBooking);
    roster.participants[2].meeting_point = { latitude: 0, longitude: 0 };
    return { ok: true, status: 200, data: roster };
  });
  await page.start();
  assert.equal(page.get('serviceParticipantNotice').hidden, true, 'executor has no missing-point notice');
  assert.equal(page.get('servicePointHint').hidden, true, 'read-only executor has no point-edit instruction');
  assert.equal(page.get('serviceSetPoint').hidden, true, 'executor without requester booking cannot publish');
  assert.equal(page.get('serviceCandidatePin').hidden, true, 'read-only executor has no candidate pin');
  assert.equal(page.get('serviceRemovePoint').hidden, true);
  assert.equal(page.get('serviceCancelPoint').hidden, true);
  assert.equal(page.map.markers.length, 2, 'executor sees offer and published participant point: ' + page.map.markers.length);
  const unknownGenderMarker = page.map.markers.find((marker) => marker.options.icon.className.includes('service-participant-point'));
  assert.ok(unknownGenderMarker.options.icon.className.includes('service-gender-unknown'));
  assert.equal(unknownGenderMarker.options.icon.html.children[0].hidden, true);
  assert.equal(unknownGenderMarker.options.icon.html.children[1].hidden, false,
    'missing avatar uses neutral initials fallback');
  ownerHasBooking = true;
  await page.window.fire('focus');
  assert.equal(page.get('serviceSetPoint').hidden, false, 'executor with own confirmed point can edit');
  assert.equal(page.get('serviceCandidatePin').hidden, true, 'eligible executor starts in saved-point view');
  assert.equal(page.get('serviceSetPoint').textContent, 'Изменить место встречи');
  assert.equal(page.get('serviceRemovePoint').hidden, false);
  await page.get('serviceSetPoint').trigger('click');
  assert.equal(page.get('serviceCandidatePin').hidden, false, 'editing explicitly shows the candidate pin');
  assert.equal(page.get('servicePointHint').hidden, false, 'eligible editor sees the short instruction');
  assert.equal(page.get('serviceSetPoint').textContent, 'Сохранить место встречи');
  await page.get('serviceCancelPoint').trigger('click');
  await page.get('serviceRemovePoint').trigger('click');
  assert.deepEqual(deleteRequest, { offer_sid: 'SERVICE0001' }, 'delete request changes only the viewer booking');
  assert.equal(page.get('mapStatus').textContent, 'Точка удалена, но не удалось обновить участников.');
  assert.equal(page.map.markers.length, 2, 'executor keeps peer marker when post-delete refresh fails');
  assert.ok(page.map.markers.some((marker) => marker.options.title.includes('Другой')));
  assert.equal(page.get('serviceSetPoint').hidden, true, 'executor without own booking cannot keep editing');
}

async function acknowledgedDeleteBeatsInflightRosterTest() {
  let published = true;
  let pendingRead = null;
  let failAfterDelete = false;
  const page = makePage('?service=on&participants=on&offer_sid=SERVICE0001', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/service/participants') {
      if (pendingRead) {
        const held = pendingRead;
        pendingRead = null;
        return new Promise((resolve) => { held.resolve = resolve; });
      }
      if (failAfterDelete) {
        failAfterDelete = false;
        return { ok: false, status: 500, data: {} };
      }
      return { ok: true, status: 200, data: participantRoster(false, published) };
    }
    if (path === '/api/service/participant-point' && options.method === 'DELETE') {
      published = false;
      failAfterDelete = true;
      return { ok: true, status: 200, data: { point: null } };
    }
    return { ok: false, status: 500, data: {} };
  });
  await page.start();
  assert.equal(page.map.markers.length, 2);
  const heldRoster = {};
  pendingRead = heldRoster;
  const staleRead = page.window.fire('focus');
  while (!heldRoster.resolve) await new Promise((resolve) => setTimeout(resolve, 0));
  await page.get('serviceRemovePoint').trigger('click');
  assert.equal(page.get('mapStatus').textContent, 'Точка удалена, но не удалось обновить участников.');
  assert.equal(page.map.markers.length, 1, 'acknowledged delete removes peer markers even when reload fails');
  heldRoster.resolve({ ok: true, status: 200, data: participantRoster(false, true) });
  await staleRead;
  assert.equal(page.map.markers.length, 1, 'overlapping stale roster cannot restore deleted points');
}

async function participantMissingOfferPointTest() {
  const page = makePage('?service=on&participants=on&offer_sid=SERVICE0001', async (url) => {
    if (new URL(url).pathname === '/api/profile') return { ok: true, status: 200, data: {} };
    assert.equal(new URL(url).pathname, '/api/service/participants');
    return { ok: true, status: 200, data: Object.assign(participantRoster(false, false), {
      offer: { offer_sid: 'SERVICE0001', title: 'Предложение без места', address: 'Уточнить адрес', latitude: null, longitude: null }
    }) };
  });
  await page.start();
  assert.equal(page.map.markers.length, 0, 'missing offer coordinates never produce a pin');
  assert.match(page.get('serviceSelectedInfo').textContent, /не указано место на карте/);
  assert.equal(page.get('serviceOwnPointInfo').textContent, 'Ваша точка ещё не указана.');
}

async function participantMissingRosterHidesConnectionsTest() {
  const page = makePage('?service=on&participants=on&offer_sid=SERVICE0001', async () => ({
    ok: true, status: 200, data: {}
  }));
  await page.start();
  assert.equal(page.get('serviceGraphLink').hidden, true, 'missing participant roster hides connections');
}


async function ownProfilePointControlsTest() {
  const noPoint = makePage('?service=on', async (url) => {
    const path = new URL(url).pathname;
    if (path === '/api/profile') return { ok: true, status: 200, data: {} };
    if (path === '/api/service/map') return { ok: true, data: { offers: [], next_page: null } };
    return { ok: true, data: {} };
  });
  await noPoint.start();
  assert.equal(noPoint.get('profilePointControl').hidden, false, 'missing point offers explicit setup');
  assert.equal(noPoint.map.markers.some((m) => m.options.icon.className === 'service-own-point'), false,
    'missing profile coordinates create no marker');
  await noPoint.get('profilePointButton').trigger('click');
  await noPoint.get('profilePointEdit').trigger('click');
  assert.equal(noPoint.get('profilePointSave').disabled, false, 'the displayed center can be explicitly saved');

  let resolveSave;
  const pending = makePage('?service=on', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/profile' && options.method === 'PUT') return new Promise((resolve) => { resolveSave = resolve; });
    if (path === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/service/map') return { ok: true, data: { offers: [], next_page: null } };
    return { ok: true, data: {} };
  });
  await pending.start();
  await pending.get('profilePointButton').trigger('click');
  await pending.get('profilePointEdit').trigger('click');
  pending.map.center = { lat: 5, lng: 181 };
  await pending.map.fire('moveend');
  const saveInFlight = pending.get('profilePointSave').trigger('click');
  while (!resolveSave) await new Promise((resolve) => setTimeout(resolve, 0));
  await pending.get('profilePointCancel').trigger('click');
  await pending.get('profilePointButton').trigger('click');
  assert.equal(pending.get('profilePointMenu').hidden, false, 'pending save cannot close the menu');
  assert.equal(pending.get('profilePointSave').hidden, false, 'pending save cannot cancel editing');
  resolveSave({ ok: true, data: {} });
  await saveInFlight;
  assert.equal(pending.get('serviceCandidatePin').hidden, true, 'successful profile save clears the candidate pin');

  for (const mode of ['rental', 'service', 'participants']) {
    const calls = [];
    let failSave = true;
    const query = mode === 'rental' ? '' : mode === 'participants' ?
      '?service=on&participants=on&offer_sid=SERVICE0001' : '?service=on';
    const page = makePage(query, async (url, options = {}) => {
      const path = new URL(url).pathname;
      calls.push({ path, options });
      if (path === '/api/profile' && options.method === 'PUT') {
        if (failSave) { failSave = false; return { ok: false, status: 500, data: {} }; }
        return { ok: true, status: 200, data: {} };
      }
      if (path === '/api/profile') return { ok: true, status: 200, data: { latitude: 2, longitude: 3 } };
      if (path === '/api/get_bot_data/') return { ok: true, data: { username: 'DoveraBot' } };
      if (path === '/api/rental/search/') return { ok: true, data: { offers: [] } };
      if (path === '/api/user/points/') return { ok: true, data: { points: [] } };
      if (path === '/api/service/map') return { ok: true, data: { offers: [], next_page: null } };
      if (path === '/api/service/participants') return { ok: true, status: 200, data: {
        offer: offer('SERVICE0001', 'Offer', 10, 10), viewer_is_executor: false, viewer_has_point: true,
        participants: [{ id: 2, uuid: 'viewer-uuid', first_name: 'Viewer', is_viewer: true, meeting_point: { latitude: 2, longitude: 3 } }]
      } };
      return { ok: true, data: {} };
    });
    await page.start();
    assert.equal(page.map.zoomControl.position, 'bottomleft', mode + ' positions Leaflet zoom at bottom-left');
    assert.equal(page.get('profilePointControl').hidden, false, mode + ' shows profile control');
    if (mode !== 'participants') assert.equal(page.map.markers.filter((m) => m.options.icon.className === 'service-own-point').length, 1,
      mode + ' renders the profile marker');
    if (mode === 'participants') {
      assert.equal(page.map.markers.filter((m) => m.options.icon.className === 'service-own-point').length, 0,
        'coincident profile and meeting points do not duplicate the own marker');
      const ownMeeting = page.map.markers.find((m) => m.options.icon.className.includes('is-viewer-own'));
      assert.ok(ownMeeting, 'coincident viewer meeting marker keeps its own-point styling');
      assert.equal(ownMeeting.options.icon.html, 'вы');
    }
    const zoom = page.map.zoom;
    await page.get('profilePointButton').trigger('click');
    assert.equal(page.map.zoom, zoom, 'own-point control preserves zoom');
    assert.equal(page.get('profilePointMenu').hidden, false);
    await page.get('profilePointEdit').trigger('click');
    assert.equal(page.get('profilePointSave').disabled, false, 'the displayed center can be saved');
    assert.equal(page.get('serviceCandidatePin').hidden, false, mode + ' profile selection shows the candidate pin');
    await page.get('profilePointCancel').trigger('click');
    assert.equal(calls.filter((c) => c.path === '/api/profile' && c.options.method === 'PUT').length, 0,
      'cancel does not write');
    await page.get('profilePointEdit').trigger('click');
    page.map.center = { lat: 5, lng: 181 };
    await page.map.fire('moveend');
    await page.get('profilePointSave').trigger('click');
    assert.equal(page.get('profilePointSave').hidden, false, 'failed save remains retryable');
    await page.get('profilePointSave').trigger('click');
    assert.equal(page.get('profilePointSave').hidden, true, 'successful retry exits editing');
    const puts = calls.filter((c) => c.path === '/api/profile' && c.options.method === 'PUT');
    assert.equal(puts.length, 2);
    assert.equal(puts[1].options.json.uuid, 'viewer-uuid');
    assert.equal(puts[1].options.json.latitude, 5);
    assert.equal(calls.some((c) => c.path === '/api/service/participant-point'), false,
      'profile edit never writes booking meeting point');
    if (mode === 'participants') {
      assert.ok(page.map.markers.some((m) => m.coords[0] === 2 && m.coords[1] === 3),
        'meeting marker stays at its separate booking coordinate');
      assert.ok(page.map.markers.some((m) => m.options.icon.className === 'service-own-point' &&
        m.coords[0] === 5 && m.coords[1] === -179), 'profile marker follows only the saved profile point');
    }
  }
}


async function participantProposalPopupTest() {
  const page = makePage('?service=on&participants=on&offer_sid=SERVICE0001', async (url, options = {}) => {
    const path = new URL(url).pathname;
    if (path === '/api/service/send/') return { ok: true, status: 200, data: { sent: true } };
    if (path === '/api/profile') return { ok: true, data: {} };
    if (path === '/api/service/participants') return { ok: true, status: 200, data: {
      offer: { offer_sid: 'SERVICE0001', title: '<Safe & visible>', address: '55.75, 37.61', advance_amount: '10.00',
        latitude: 10, longitude: 20, photo_url: '/proposal.jpg' },
      participants: [], links: [], viewer_is_executor: true, viewer_has_point: false
    } };
    return { ok: true, data: {} };
  });
  await page.start();
  const marker = page.map.markers.find((item) => item.options.icon.className === 'service-offer-point');
  const children = marker.popup.children;
  assert.equal(children[0].className, 'service-popup-photo');
  assert.equal(children[1].textContent, '<Safe & visible>');
  assert.equal(children.some((node) => node.textContent === '55.75, 37.61'), false);
  const sendButton = children.find((node) => node.className === 'service-popup-action');
  assert.equal(sendButton.textContent, 'Открыть предложение');
  await sendButton.trigger('click');
  assert.equal(page.get('mapStatus').textContent, 'Предложение отправлено в Telegram');
  await children[0].trigger('error');
  assert.equal(children[0].hidden, true);
}

async function participantConnectionsEncodeSidTest() {
  const sid = 'Service +/?';
  const page = makePage('?service=on&participants=on&offer_sid=' + encodeURIComponent(sid), async () => ({
    ok: true, status: 200, data: participantRoster(false, false)
  }));
  await page.start();
  assert.equal(page.get('serviceGraphLink').href,
    'https://d3.doverabot.ru/?service_offer_sid=' + encodeURIComponent(sid));
  assert.doesNotMatch(page.get('serviceGraphLink').href, /auth|token|uuid=/i);
}

async function proposalSendBehaviorTest() {
  const calls = [];
  let finishSend;
  let result = { ok: false, status: 502, data: { detail: 'Не удалось отправить предложение. Попробуйте ещё раз.' } };
  const page = makePage('?service=on&offer_sid=SERVICE0001&auth_token=secret', async (url, options = {}) => {
    const path = new URL(url).pathname;
    calls.push({ path, options });
    if (path === '/api/profile') return { ok: true, status: 200, data: {} };
    if (path === '/api/service/map') return { ok: true, status: 200, data: {
      offers: [offer('SERVICE0001', 'Proposal', 1, 2)],
      selected_offer: offer('SERVICE0001', 'Proposal', 1, 2), next_page: null,
    } };
    if (path === '/api/service/send/') return new Promise((resolve) => { finishSend = resolve; });
    return { ok: true, data: {} };
  });
  await page.start();
  const marker = page.map.markers.find((item) => !item.options.icon);
  const button = marker.popup.children[0].children.find((node) => node.className === 'service-popup-action');
  const first = button.trigger('click');
  assert.equal(button.disabled, true, 'send is disabled while request is pending');
  await button.trigger('click');
  assert.equal(calls.filter((call) => call.path === '/api/service/send/').length, 1, 'pending click cannot send twice');
  assert.equal(page.get('mapStatus').textContent, 'Отправляем предложение в Telegram…');
  const sendCall = calls.find((call) => call.path === '/api/service/send/');
  assert.equal(sendCall.options.method, 'POST');
  assert.deepEqual(sendCall.options.json, { offer_sid: 'SERVICE0001' });
  assert.equal(sendCall.options.auth_token, 'token-secret');
  finishSend(result);
  await first;
  assert.equal(button.disabled, false, 'delivery failure allows retry');
  assert.equal(page.get('mapStatus').textContent, result.data.detail);

  result = { ok: true, status: 200, data: { sent: false } };
  const second = button.trigger('click');
  finishSend(result);
  await second;
  assert.equal(button.disabled, false, 'HTTP 200 without confirmed delivery allows retry');
  assert.match(page.get('mapStatus').textContent, /Не удалось отправить/);

  result = { ok: true, status: 200, data: { sent: true } };
  const third = button.trigger('click');
  finishSend(result);
  await third;
  assert.equal(page.get('mapStatus').textContent, 'Предложение отправлено в Telegram');
  assert.equal(button.disabled, true, 'confirmed delivery cannot be accidentally repeated');

  const unauthenticated = makePage('?service=on&offer_sid=SERVICE0001', async (url) => {
    const path = new URL(url).pathname;
    if (path === '/api/service/map') return { ok: true, status: 200, data: {
      offers: [offer('SERVICE0001', 'Proposal', 1, 2)], next_page: null,
    } };
    return { ok: true, data: {} };
  });
  unauthenticated.window.check_auth = async () => null;
  await unauthenticated.start();
  const unauthMarker = unauthenticated.map.markers.find((item) => !item.options.icon);
  await unauthMarker.popup.children[0].children.find((node) => node.className === 'service-popup-action').trigger('click');
  assert.equal(unauthenticated.get('mapStatus').textContent, 'Войдите и откройте Telegram, чтобы получить предложение.');
}

async function publicGroupMapTest() {
  const calls = [];
  const page = makePage('?chat_id=-123', async (url, options = {}) => {
    calls.push({ path: new URL(url).pathname, options });
    return { ok: true, data: { points: [{ latitude: 4, longitude: 5, title: 'Друг' }] } };
  });
  page.window.check_auth = async () => null;
  await page.start();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].path, '/api/user/points/');
  assert.equal(calls[0].options.params.chat_id, '-123');
  assert.ok(page.map.markers.some(m => m.options.title === 'Друг'));
  await page.get('mapMenuButton').trigger('click');
  assert.equal(page.get('profilePointEdit').hidden, true);
  assert.equal(page.get('groupProfileRetry').hidden, true);
  assert.match(page.get('profilePointInfo').textContent, /Telegram/);
  assert.equal(page.get('groupGraphLink').focused, true);
}

async function groupProfileRetryTest() {
  let attempts = 0;
  const page = makePage('?chat_id=-123&mini_app=1', async (url) => {
    if (new URL(url).pathname === '/api/profile') {
      attempts += 1;
      return attempts === 1 ? { ok: false, status: 500 } : { ok: true, data: {} };
    }
    return { ok: true, data: { nodes: [], links: [] } };
  });
  await page.start();
  await page.get('mapMenuButton').trigger('click');
  assert.equal(page.get('profilePointMenu').hidden, false);
  assert.equal(page.get('groupProfileRetry').hidden, false);
  assert.equal(page.get('profilePointEdit').hidden, true);
  assert.equal(page.get('groupGraphLink').href, '/graph/?tgr=-123');
  await page.get('groupProfileRetry').trigger('click');
  assert.equal(page.get('groupProfileRetry').hidden, true);
  assert.equal(page.get('profilePointEdit').hidden, false);
}

async function groupMissingPointTest() {
  const calls = [];
  const page = makePage('?chat_id=-123', async (url, options = {}) => {
    calls.push({ path: new URL(url).pathname, options });
    return new URL(url).pathname === '/api/profile' ?
      { ok: true, data: {} } : { ok: true, data: { nodes: [{ id: 1, latitude: 4, longitude: 5 }], links: [] } };
  });
  await page.start();
  assert.equal(page.get('serviceCandidatePin').hidden, false);
  assert.equal(page.get('profilePointSave').disabled, false);
  assert.deepEqual([page.map.center.lat, page.map.center.lng], [4, 5]);
  await page.get('profilePointCancel').trigger('click');
  assert.equal(calls.filter(c => c.options.method === 'PUT').length, 0);
}

async function groupTrustLinesTest() {
  const page = makePage('?chat_id=-123', async (url) => new URL(url).pathname === '/api/profile' ?
    { ok: true, data: { latitude: 2, longitude: 3 } } : { ok: true, data: {
      nodes: [{ id: 1, latitude: 0, longitude: 0 }, { id: 2, latitude: 1, longitude: 1 }, { id: 3 }],
      links: [{ source: 1, target: 2, attitude: 't' }, { source: 2, target: 1, attitude: 't' },
        { source: 1, target: 3, attitude: 't' }, { source: 1, target: 2, attitude: 'a' }],
    } });
  await page.start();
  assert.equal(page.map.markers.filter(marker => marker.options.color === '#35805b').length, 2);
}

async function groupOffersTest() {
  const calls = [];
  const page = makePage('?chat_id=-123', async (url, options = {}) => {
    const path = new URL(url).pathname;
    calls.push({ path, options });
    if (path === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/group/map/') return { ok: true, data: { nodes: [{ id: 1, first_name: 'Person', latitude: 1, longitude: 2 }], links: [] } };
    if (path === '/api/service/map') return { ok: true, data: { offers: [{ title: 'Offer', latitude: 4, longitude: 5 }], next_page: null } };
    return { ok: true, data: {} };
  });
  await page.start();
  assert.equal(calls.filter(call => call.path === '/api/service/map').length, 0);
  await page.get('groupEvening').trigger('click');
  assert.equal(calls.find(call => call.path === '/api/service/map').options.params.group_chat_id, '-123');
  assert.ok(page.map.markers.some(marker => marker.options.title === 'Offer'));
  assert.ok(!page.map.markers.some(marker => marker.options.title === 'Person'));
  await page.get('groupPeople').trigger('click');
  assert.ok(page.map.markers.some(marker => marker.options.title === 'Person'));
  assert.ok(!page.map.markers.some(marker => marker.options.title === 'Offer'));
  await page.get('groupEvening').trigger('click');
  assert.equal(calls.filter(call => call.path === '/api/service/map').length, 2);
  await page.get('groupGraphLink').trigger('click', { preventDefault() {} });
  await page.get('groupSphereMenuButton').trigger('click');
  assert.equal(page.get('groupSphereCurrent').getAttribute('aria-current'), 'true');
  await page.get('groupSphereBack').trigger('click');
  assert.equal(page.get('groupSphereMenu').hidden, true);
  assert.ok(page.map.markers.some(marker => marker.options.title === 'Person'));
  assert.ok(!page.map.markers.some(marker => marker.options.title === 'Offer'));
}

async function groupLateOffersTest() {
  let finish;
  const page = makePage('?chat_id=-123', async (url) => {
    const path = new URL(url).pathname;
    if (path === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/group/map/') return { ok: true, data: { nodes: [{ id: 1, first_name: 'Person', latitude: 1, longitude: 2 }], links: [] } };
    if (path === '/api/service/map') return new Promise(resolve => { finish = resolve; });
    return { ok: true, data: {} };
  });
  await page.start();
  const loading = page.get('groupEvening').trigger('click');
  await page.get('groupPeople').trigger('click');
  finish({ ok: true, data: { offers: [{ title: 'Offer', latitude: 4, longitude: 5 }], next_page: null } });
  await loading;
  assert.ok(page.map.markers.some(marker => marker.options.title === 'Person'));
  assert.ok(!page.map.markers.some(marker => marker.options.title === 'Offer'));
}

async function groupLegacyOfferTest() {
  const calls = [];
  const page = makePage('?chat_id=-123', async url => {
    const path = new URL(url).pathname;
    calls.push(path);
    if (path === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/group/map/') return { ok: true, data: { nodes: [], links: [] } };
    if (path === '/api/service/map') return { ok: true, data: { offers: [{ kind: 'offer', uuid: 'legacy-id', title: '<Legacy>', latitude: 4, longitude: 5 }], next_page: null } };
    return { ok: true, data: {} };
  });
  await page.start();
  await page.get('groupEvening').trigger('click');
  const popup = page.map.markers.find(marker => marker.options.title === '<Legacy>').popup.children[0];
  assert.equal(popup.children[0].textContent, '<Legacy>');
  assert.equal(popup.children[1].href, 'https://t.me/DoveraBot?start=offer-legacy-id');
  assert.equal(popup.children[1].textContent, 'Открыть предложение');
  assert.equal(calls.includes('/api/service/send/'), false);
}

async function groupProgressTest() {
  let finish, progress;
  const page = makePage('?chat_id=-123', async (url, options = {}) => {
    if (new URL(url).pathname === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    return new Promise(resolve => {
      progress = options.onProgress;
      finish = resolve;
    });
  });
  const loading = page.start();
  while (!finish) await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(page.get('groupLoadProgress').hidden, false);
  assert.equal(page.get('groupLoadProgress').textContent, 'Загрузка карты: ожидание данных…');
  progress({ received: 12, total: 0 });
  assert.equal(page.get('groupLoadProgress').textContent, 'Загрузка карты: получено 12 байт');
  progress({ received: 40, total: 100 });
  assert.equal(page.get('groupLoadProgress').textContent, 'Загрузка карты: получено 40 из 100 байт');
  finish({ ok: true, data: { nodes: [], links: [] } });
  await loading;
  assert.equal(page.get('groupLoadProgress').hidden, true);
}

async function groupTimeoutTest() {
  let finish, progress, timeout;
  const page = makePage('?chat_id=-123', async (url, options = {}) => {
    if (new URL(url).pathname === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    progress = options.onProgress;
    return new Promise(resolve => { finish = resolve; });
  });
  page.window.setTimeout = callback => { timeout = callback; return 1; };
  page.window.clearTimeout = () => {};
  const loading = page.start();
  while (!finish) await new Promise(resolve => setTimeout(resolve, 0));
  timeout();
  await loading;
  assert.equal(page.get('groupLoadProgress').hidden, true);
  assert.match(page.get('mapStatus').textContent, /Не удалось/);
  progress({ received: 1, total: 2 });
  finish({ ok: true, data: { nodes: [], links: [] } });
  assert.match(page.get('mapStatus').textContent, /Не удалось/);
}

async function meetAuthWaitTest(succeeds) {
  let timeout;
  let resolveAuth;
  let authCalls = 0;
  let mounts = 0;
  const calls = [];
  const page = makePage('?dating=1', async (url, options = {}) => {
    calls.push(new URL(url).pathname);
    assert.equal(options.method || 'GET', 'GET');
    return {ok: true, data: {latitude: null, longitude: null}};
  });
  page.window.check_auth = (redirect, fresh) => {
    assert.equal(redirect, false);
    assert.equal(fresh, false);
    authCalls += 1;
    return new Promise(resolve => { resolveAuth = resolve; });
  };
  page.window.setTimeout = (callback, milliseconds) => {
    assert.equal(milliseconds, 30000);
    timeout = callback;
    return 1;
  };
  page.window.get_telegram_auth_stage = () => 'request';
  page.window.get_telegram_auth_diagnostics = () => 'Запрос: ожидает ответ';
  page.window.datingGame = {mount() { mounts += 1; return () => {}; }};

  const loading = page.start();
  const progress = page.get('groupLoadProgress');
  const info = page.get('profilePointInfo');
  timeout();
  assert.equal(progress.hidden, false);
  assert.match(progress.textContent, /auth_timeout_request/);
  assert.ok(progress.textContent.includes('/meet'));
  assert.equal(page.get('profilePointMenu').hidden, false);
  const notice = info.firstChild;
  assert.equal(notice.children[1].className, 'map-error-body');
  assert.equal(notice.children[1].lastChild.textContent, 'Запрос: ожидает ответ');
  assert.equal(mounts, 0);
  assert.deepEqual(calls, []);

  page.window.get_telegram_auth_diagnostics = () => 'Запрос: завершён';
  page.window.telegram_web_app_auth_error = 'auth_network_error';
  resolveAuth(succeeds ? {auth_token: 'token', user_uuid: 'viewer-uuid'} : null);
  await loading;
  assert.equal(authCalls, 1);
  assert.equal(progress.hidden, true);
  assert.ok(!info.children.includes(notice));
  assert.ok(!info.textContent.includes('auth_timeout_request'));
  assert.equal(mounts, succeeds ? 1 : 0);
  if (succeeds) {
    assert.deepEqual(calls, ['/api/profile']);
  } else {
    assert.deepEqual(calls, []);
    assert.equal(page.get('profilePointMenu').hidden, false);
    assert.match(info.textContent, /auth_network_error/);
    assert.equal(info.children[1].lastChild.textContent, 'Запрос: завершён');
  }
}

async function groupAuthTimeoutTest(sdkAvailable = true, stage = null) {
  let timeout;
  const calls = [];
  const page = makePage('?chat_id=-123', async (url) => {
    calls.push(new URL(url).pathname);
    return { ok: true, data: { points: [{ latitude: 4, longitude: 5, title: 'Друг' }] } };
  });
  if (!sdkAvailable) page.window.Telegram = undefined;
  if (stage !== null) page.window.get_telegram_auth_stage = () => stage;
  page.window.get_telegram_auth_diagnostics = () => 'Запрос: ожидает ответ';
  page.window.check_auth = () => new Promise(() => {});
  page.window.setTimeout = callback => { timeout = callback; return 1; };
  const loading = page.start();
  assert.equal(page.get('profilePointControl').hidden, false);
  assert.equal(page.get('groupLoadProgress').textContent, 'Авторизация в Telegram…');
  await page.get('mapMenuButton').trigger('click');
  assert.equal(page.get('profilePointMenu').hidden, false);
  timeout();
  await loading;
  assert.deepEqual(calls, ['/api/user/points/']);
  assert.ok(page.map.markers.some(marker => marker.options.title === 'Друг'));
  assert.equal(page.get('profilePointControl').hidden, false);
  assert.equal(page.get('profilePointMenu').hidden, false);
  assert.ok(page.get('profilePointInfo').textContent.includes(sdkAvailable ? 'auth_timeout' : 'sdk_timeout'));
  assert.equal(page.get('profilePointInfo').textContent.includes('_' + stage), ['sdk', 'request', 'body', 'redeem'].includes(stage));
  assert.ok(!page.get('profilePointInfo').textContent.includes('secret'));
  assert.equal(page.get('groupLoadProgress').hidden, true);
  assert.equal(page.get('profilePointInfo').children[0].textContent, 'Запрос: ожидает ответ');
}

async function groupAuthErrorTest() {
  assert.match(fs.readFileSync('frontend/rent_map/style.css', 'utf8'), /\.profile-point-menu\s*>\s*\[hidden\]\s*\{\s*display:\s*none\s*!important\s*;/);
  for (const [code, reject, expected] of [
    ['sdk_unavailable', false, 'sdk_unavailable'],
    ['init_data_missing', false, 'init_data_missing'],
    ['auth_network_error', false, 'auth_network_error'],
    ['auth_response_invalid', false, 'auth_response_invalid'],
    ['auth_http_400', false, 'auth_http_400'],
    ['secret', false, 'Откройте карту из Telegram'],
    ['', true, 'unexpected_error'],
  ]) {
    const page = makePage('?chat_id=-123&mini_app=1', async () => ({ ok: true, data: { points: [] } }));
    page.window.telegram_web_app_auth_error = code;
    page.window.check_auth = async () => { if (reject) throw new Error('secret'); return null; };
    await page.start();
    assert.ok(page.get('profilePointInfo').textContent.includes(expected));
    assert.ok(!page.get('profilePointInfo').textContent.includes('secret'));
    assert.equal(page.get('groupLoadProgress').hidden, true);
  }
}

async function groupEveningTest() {
  const calls = [];
  let points = [{ user_id: 1, is_self: false, name: 'Друг', latitude: 4, longitude: 5, expires_at: '2099-01-01T00:00:00Z' },
    { user_id: 3, name: 'Уже ушёл', latitude: 6, longitude: 7, expires_at: '2000-01-01T00:00:00Z' }];
  const page = makePage('?chat_id=-123', async (url, options = {}) => {
    const path = new URL(url).pathname;
    calls.push({ path, options });
    if (path === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/group/map/') return { ok: true, data: { nodes: [], links: [] } };
    if (path === '/api/group/evening/' && options.method === 'PUT') {
      points = [{ user_id: 2, is_self: true, name: 'Я', latitude: options.json.latitude, longitude: options.json.longitude, expires_at: '2099-01-01T00:00:00Z' }];
      return { ok: true, data: points[0] };
    }
    if (path === '/api/group/evening/' && options.method === 'DELETE') { points = []; return { ok: true }; }
    if (path === '/api/group/evening/') return { ok: true, data: { points, server_time: new Date().toISOString() } };
    throw new Error('unexpected API request: ' + path);
  });
  await page.start();
  await page.get('groupEvening').trigger('click');
  const marker = page.map.markers.find(item => item.options.title === 'Друг');
  assert.ok(marker);
  assert.equal(page.map.markers.some(item => item.options.title === 'Уже ушёл'), false);
  await marker.popup.children[1].trigger('click');
  assert.deepEqual([page.map.center.lat, page.map.center.lng], [4, 5]);
  assert.equal(page.get('serviceCandidatePin').hidden, false);
  await page.get('eveningCancel').trigger('click');
  assert.equal(calls.some(call => call.options.method === 'PUT'), false);
  await page.get('eveningEdit').trigger('click');
  page.map.center = { lat: 8, lng: 9 };
  await page.get('eveningSave').trigger('click');
  const put = calls.find(call => call.options.method === 'PUT');
  assert.equal(put.path, '/api/group/evening/');
  assert.equal(put.options.json.chat_id, '-123');
  assert.equal(put.options.json.latitude, 8);
  assert.equal(page.get('eveningRemove').hidden, false);
  await page.get('eveningRemove').trigger('click');
  assert.equal(calls.filter(call => call.options.method === 'DELETE').length, 1);
  await page.get('groupPeople').trigger('click');
  assert.equal(page.get('groupEvening').attributes['aria-pressed'], 'false');
  await page.get('groupEvening').trigger('click');
  assert.equal(calls.filter(call => call.path === '/api/group/evening/' && !call.options.method).length, 4);
}

async function groupEveningExpiryTest() {
  let now = Date.parse('2026-01-01T12:00:00Z'), timer;
  class Clock extends Date { static now() { return now; } }
  const page = makePage('?chat_id=-123', async url => {
    const path = new URL(url).pathname;
    if (path === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/group/map/') return { ok: true, data: { nodes: [], links: [] } };
    return { ok: true, data: { server_time: '2026-01-01T12:00:00Z', points: [
      { name: 'До полуночи', latitude: 1, longitude: 2, expires_at: '2026-01-01T12:00:01Z' }
    ] } };
  }, false, Clock);
  await page.start();
  page.window.setTimeout = callback => { timer = callback; };
  await page.get('groupEvening').trigger('click');
  assert.ok(page.map.markers.some(item => item.options.title === 'До полуночи'));
  now += 1001;
  timer();
  assert.equal(page.map.markers.some(item => item.options.title === 'До полуночи'), false);
}

async function groupMapTest() {
  const calls = [];
  let failSave = true;
  const page = makePage('?chat_id=-123&mini_app=1', async (url, options = {}) => {
    const path = new URL(url).pathname;
    calls.push({ path, options });
    if (path === '/api/profile' && options.method === 'PUT') {
      if (failSave) { failSave = false; return { ok: false }; }
      return { ok: true, data: {} };
    }
    if (path === '/api/profile') return { ok: true, data: { latitude: 2, longitude: 3 } };
    if (path === '/api/group/map/') return { ok: true, data: { nodes: [{ id: 1, latitude: 4, longitude: 5, first_name: 'Друг' }, { id: 2 }, { id: 3, latitude: 91, longitude: 5 }], links: [{ source: 1, target: 2 }, { source: 1, target: 1 }] } };
    throw new Error('unexpected API request: ' + path);
  });
  await page.start();
  const frame = page.get('groupSphereFrame');
  const sent = [];
  frame.contentWindow = { postMessage(message, origin) { sent.push({ message, origin }); } };
  assert.equal(calls.filter(c => c.path === '/api/group/map/').length, 1);
  const request = calls.find(c => c.path === '/api/group/map/');
  assert.deepEqual(Object.keys(request.options.params), ['chat_id']);
  assert.equal(request.options.params.chat_id, '-123');
  assert.equal(request.options.auth_token, 'token-secret');
  assert.ok(page.map.markers.some(m => m.options.title === 'Друг'));
  await page.get('groupGraphLink').trigger('click', { preventDefault() {} });
  page.window._events.message({ origin: 'https://other.test', source: frame.contentWindow, data: { type: 'group-graph-ready' } });
  page.window._events.message({ origin: 'https://map.test', source: {}, data: { type: 'group-graph-ready' } });
  assert.equal(sent.length, 0);
  page.window._events.message({ origin: 'https://map.test', source: frame.contentWindow, data: { type: 'group-graph-ready' } });
  assert.equal(sent.length, 1);
  assert.equal(sent[0].origin, 'https://map.test');
  assert.deepEqual(Array.from(sent[0].message.data.nodes, node => node.id), [1]);
  assert.equal(sent[0].message.data.links.length, 1);
  await page.get('groupSphereBack').trigger('click');
  await page.get('groupGraphLink').trigger('click', { preventDefault() {} });
  assert.equal(calls.filter(c => c.path === '/api/group/map/').length, 1, 'switching views does not refetch');
  await page.get('mapMenuButton').trigger('click');
  await page.get('profilePointEdit').trigger('click');
  await page.get('profilePointCancel').trigger('click');
  assert.equal(calls.filter(c => c.options.method === 'PUT').length, 0);
  await page.get('profilePointEdit').trigger('click');
  page.map.center = { lat: 8, lng: 9 };
  await page.map.fire('moveend');
  await page.get('profilePointSave').trigger('click');
  assert.equal(calls.filter(c => c.path === '/api/group/map/').length, 1);
  await page.get('profilePointSave').trigger('click');
  assert.equal(calls.filter(c => c.path === '/api/group/map/').length, 2);
  assert.equal(page.get('profilePointSave').hidden, true);
}

(async () => {
  await publicGroupMapTest();
  await groupProfileRetryTest();
  await groupMissingPointTest();
  await groupTrustLinesTest();
  await groupOffersTest();
  await groupLateOffersTest();
  await groupLegacyOfferTest();
  await groupProgressTest();
  await groupTimeoutTest();
  await meetAuthWaitTest(true);
  await meetAuthWaitTest(false);
  await groupAuthTimeoutTest();
  await groupAuthTimeoutTest(false);
  for (const stage of ['sdk', 'request', 'body', 'redeem', 'secret']) await groupAuthTimeoutTest(true, stage);
  await groupAuthErrorTest();
  await groupEveningTest();
  await groupEveningExpiryTest();
  await groupMapTest();
  await serviceModeTest();
  await generalServiceMapTest();
  await missingSelectedTest();
  await deniedRefreshClearsMarkersTest();
  await unavailableMapTest();
  await profileDenialHidesCandidateTest();
  await rentalRegressionTest();
  await ownProfilePointControlsTest();
  await participantsModeTest();
  await participantSearchTest();
  await participantOwnerControlsTest();
  await acknowledgedDeleteBeatsInflightRosterTest();
  await participantMissingOfferPointTest();
  await participantMissingRosterHidesConnectionsTest();
  await participantConnectionsEncodeSidTest();
  await participantProposalPopupTest();
  await proposalSendBehaviorTest();
  process.stdout.write('service map client checks passed\n');
})().catch((error) => {
  process.stderr.write(error.stack + '\n');
  process.exitCode = 1;
});
