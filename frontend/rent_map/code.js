(function () {
  'use strict';

  var SEARCH_LIMIT = 50;
  var GROUP_MAP_AUTH_EXPIRED = 'Время входа истекло. Закройте мини-приложение и откройте карту заново из Telegram.';
  var MOSCOW = [55.75222, 37.61556];
  var FILTER_KEYS = [
    'rental_query',
    'rental_equipment_type',
    'rental_date_from',
    'rental_date_to',
    'rental_price_max',
    'rental_trusted_only',
    'rental_uuid'
  ];
  var BOUNDS_KEYS = ['lat_south', 'lat_north', 'lng_west', 'lng_east'];

  // SUBJECT_VISUALS_START
  var SUBJECT_VISUALS = Object.freeze({
    person: Object.freeze({ shape: 'circle', badge: '', label: 'Человек' }),
    organization: Object.freeze({ shape: 'rounded-square', badge: '🏢', label: 'Организация' }),
    bot: Object.freeze({ shape: 'square', badge: '⚙', label: 'Бот' }),
    group: Object.freeze({ shape: 'hexagon', badge: '👥', label: 'Группа' }),
    channel: Object.freeze({ shape: 'diamond', badge: '📣', label: 'Канал' }),
    unknown: Object.freeze({ shape: 'circle', badge: '?', label: 'Неизвестно' })
  });

  function subjectVisualFor(subject) {
    var rawKind = subject && subject.subject_kind;
    var kind = Object.prototype.hasOwnProperty.call(SUBJECT_VISUALS, rawKind) ? rawKind : 'person';
    if (!rawKind && subject && subject.is_org) kind = 'organization';
    var visual = SUBJECT_VISUALS[kind];
    return Object.assign({ kind: kind || 'person', confirmed: subject && subject.subject_kind_confirmed !== false }, visual);
  }

  if (typeof window !== 'undefined') {
    window.DoverabotSubjectVisuals = { SUBJECT_VISUALS: SUBJECT_VISUALS, subjectVisualFor: subjectVisualFor };
  }
  // SUBJECT_VISUALS_END

  var el = {};
  var state = {
    auth: null,
    botUsername: 'DoveraBot',
    map: null,
    serviceMode: false,
    groupChatId: '',
    serviceOfferSid: '',
    serviceOffers: [],
    serviceSelectedOffer: null,
    serviceOwnPoint: null,
    serviceOwnProfile: null,
    mapPointPicker: null,
    serviceMarkers: [],
    serviceOwnMarker: null,
    profilePointMenuOpen: false,
    profileControlsBound: false,
    mapViewportResize: null,
    rentalMapMenuOpen: false,
    serviceReady: false,
    serviceLoadId: 0,
    serviceHasViewport: false,
    serviceCenter: MOSCOW,
    serviceZoom: 10,
    serviceParticipantsMode: false,
    serviceParticipantRoster: null,
    serviceParticipantMarkers: [],
    serviceParticipantMarkersById: Object.create(null),
    serviceSearchSelectedId: '',
    serviceSearchOpen: false,
    serviceOfferMarker: null,
    serviceRequestId: 0,
    serviceDenied: false,
    serviceWriteDenied: false,
    serviceNoticeShown: false,
    servicePanelExpanded: false,
    serviceViewportResizeBound: false,
    markers: {},
    points: [],
    offers: [],
    selectedUuid: '',
    viewportBounds: null,
    sheetExpanded: false
  };

  function $(id) {
    return document.getElementById(id);
  }

  function setText(node, value) {
    node.textContent = value == null ? '' : String(value);
  }

  function value(id) {
    return ($(id).value || '').trim();
  }

  function isTruthy(value) {
    return value && !/^(0|false|off|no|нет)$/i.test(String(value));
  }

  function apiUrl(path) {
    return new URL(path, window.get_api_url());
  }

  function apiGet(path, params) {
    return window.api_request(apiUrl(path), { params: params });
  }

  function currentFilters() {
    return {
      rental_query: value('filterQuery'),
      rental_equipment_type: value('filterEquipment'),
      rental_date_from: value('filterDateFrom'),
      rental_date_to: value('filterDateTo'),
      rental_price_max: value('filterPriceMax'),
      rental_trusted_only: $('filterTrustedOnly').checked ? 'on' : '',
      rental_uuid: state.selectedUuid || ''
    };
  }

  function boundsParams() {
    var params = {};
    if (!state.viewportBounds) return params;
    BOUNDS_KEYS.forEach(function (key) {
      if (state.viewportBounds[key] !== undefined && state.viewportBounds[key] !== null) {
        params[key] = state.viewportBounds[key];
      }
    });
    return params;
  }

  function viewerParams() {
    var params = {};
    if (state.auth && state.auth.user_uuid) params.user_uuid = state.auth.user_uuid;
    if (state.auth && state.auth.auth_token) params.auth_token = state.auth.auth_token;
    return params;
  }

  function searchParams() {
    var filters = currentFilters();
    var params = viewerParams();
    params.number = SEARCH_LIMIT;
    if (filters.rental_query) params.query = filters.rental_query;
    if (filters.rental_equipment_type) params.equipment_type = filters.rental_equipment_type;
    if (filters.rental_date_from) params.date_from = filters.rental_date_from;
    if (filters.rental_date_to) params.date_to = filters.rental_date_to;
    if (filters.rental_price_max) params.price_max = filters.rental_price_max;
    if (filters.rental_trusted_only) params.trusted_only = filters.rental_trusted_only;
    return Object.assign(params, boundsParams());
  }

  function pointParams() {
    var filters = currentFilters();
    var params = viewerParams();
    params.rental = 'on';
    FILTER_KEYS.forEach(function (key) {
      if (filters[key]) params[key] = filters[key];
    });
    return Object.assign(params, boundsParams());
  }

  function initFiltersFromUrl() {
    var params = new URLSearchParams(window.location.search);
    $('filterQuery').value = params.get('rental_query') || '';
    $('filterEquipment').value = params.get('rental_equipment_type') || '';
    $('filterDateFrom').value = params.get('rental_date_from') || '';
    $('filterDateTo').value = params.get('rental_date_to') || '';
    $('filterPriceMax').value = params.get('rental_price_max') || '';
    $('filterTrustedOnly').checked = isTruthy(params.get('rental_trusted_only'));
    state.selectedUuid = params.get('rental_uuid') || '';
    var bounds = {};
    var hasBounds = BOUNDS_KEYS.every(function (key) {
      var raw = params.get(key);
      if (raw === null || raw === '') return false;
      var parsed = Number(raw);
      if (!Number.isFinite(parsed)) return false;
      bounds[key] = parsed;
      return true;
    });
    state.viewportBounds = hasBounds ? bounds : null;
  }

  function updateUrlState() {
    if (!window.history || !window.history.replaceState) return;
    var url = new URL(window.location.href);
    var filters = currentFilters();
    FILTER_KEYS.forEach(function (key) {
      if (filters[key]) url.searchParams.set(key, filters[key]);
      else url.searchParams.delete(key);
    });
    if (state.viewportBounds) {
      BOUNDS_KEYS.forEach(function (key) {
        url.searchParams.set(key, state.viewportBounds[key]);
      });
    } else {
      BOUNDS_KEYS.forEach(function (key) {
        url.searchParams.delete(key);
      });
    }
    window.history.replaceState(window.history.state, document.title, url.toString());
    window.DOCUMENT_URL = new URL(window.location.href);
  }

  function setMessage(message, isError) {
    setText(el.stateMessage, message || '');
    el.stateMessage.classList.toggle('is-error', Boolean(isError));
  }

  function mapLoadErrorTarget() {
    var target = el.stateMessage.nextElementSibling;
    if (!target || !target.classList.contains('map-load-error')) {
      target = document.createElement('div');
      target.className = 'map-load-error';
      el.stateMessage.after(target);
    }
    return target;
  }

  function setMapStatus(message) {
    window.clearMiniAppError(el.mapStatus);
    setText(el.mapStatus, message || '');
  }

  function appendMapErrorCopy(node) {
    var children = Array.from(node.childNodes);
    if (!children.length) return;
    var errorText = children.map(function (child) { return child.textContent; }).join('\n');
    var copyRow = document.createElement('div');
    copyRow.className = 'map-error-copy-row';
    var errorBody = document.createElement('div');
    errorBody.className = 'map-error-body';
    errorBody.setAttribute('tabindex', '0');
    errorBody.setAttribute('role', 'region');
    errorBody.setAttribute('aria-label', 'Текст ошибки');
    node.textContent = '';
    children.forEach(function (child) { errorBody.appendChild(child); });
    var copyError = document.createElement('button');
    copyError.type = 'button';
    copyError.className = 'button secondary';
    copyError.textContent = 'Скопировать текст ошибки';
    copyError.setAttribute('aria-label', copyError.textContent);
    var copyStatus = document.createElement('span');
    copyStatus.setAttribute('role', 'status');
    copyError.addEventListener('click', async function () {
      try {
        await window.navigator.clipboard.writeText(errorText);
        copyStatus.textContent = 'Текст скопирован.';
        return;
      } catch (error) {}
      var selection = window.getSelection();
      var range = document.createRange();
      range.selectNodeContents(errorBody);
      selection.removeAllRanges();
      selection.addRange(range);
      try {
        if (document.execCommand('copy')) {
          selection.removeAllRanges();
          copyStatus.textContent = 'Текст скопирован.';
          return;
        }
      } catch (error) {}
      copyStatus.textContent = 'Скопируйте выделенный текст.';
    });
    copyRow.appendChild(copyError);
    copyRow.appendChild(copyStatus);
    node.appendChild(copyRow);
    node.appendChild(errorBody);
  }

  function setMapError(title, error, retry, background) {
    setMapStatus('');
    window.showMiniAppError(el.mapStatus, {
      title: title, operation: 'Карта', error: error, retry: retry, background: background
    });
  }

  function mapWriteOutcomeUncertain(error) {
    var status = Number(error && (error.httpStatus || error.status));
    return !(status >= 400 && status < 500);
  }

  function setLoading(isLoading) {
    el.filterForm.classList.toggle('is-loading', Boolean(isLoading));
    el.filterForm.querySelectorAll('button, input, select').forEach(function (node) {
      node.disabled = Boolean(isLoading);
    });
  }

  function renderLoading() {
    el.listingList.innerHTML = '';
    for (var i = 0; i < 3; i += 1) {
      var item = document.createElement('div');
      item.className = 'listing-card skeleton-card';
      item.innerHTML = '<span></span><span></span><span></span>';
      el.listingList.appendChild(item);
    }
  }

  function formatPrice(offer) {
    if (offer.price_text) return offer.price_text;
    if (offer.price_amount) {
      return [offer.price_amount, offer.price_currency, offer.price_period].filter(Boolean).join(' ');
    }
    return 'Цена не указана';
  }

  function formatAvailability(offer) {
    var parts = [];
    if (offer.availability_text) parts.push(offer.availability_text);
    if (offer.available_from || offer.available_to) {
      parts.push((offer.available_from || '?') + ' - ' + (offer.available_to || '?'));
    }
    return parts.join(' · ') || 'Даты не указаны';
  }

  function equipmentLabel(type) {
    var labels = type.labels || {};
    if (labels.ru && labels.ru.length) return labels.ru[0];
    if (labels.en && labels.en.length) return labels.en[0];
    return type.canonical_name || type.slug || '';
  }

  function titleOf(offer) {
    return offer.title || offer.item_text || 'Прокат';
  }

  function telegramUrl(offer) {
    return 'https://t.me/' + encodeURIComponent(state.botUsername) + '?start=rent-' + encodeURIComponent(offer.uuid);
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, function (char) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char];
    });
  }

  function subjectLabel(point) {
    var visual = subjectVisualFor(point);
    return point.subject_kind_label || visual.label;
  }

  function mediaItems(offer) {
    return (offer.media || []).filter(function (item) {
      return item && (item.thumbnail_url || item.file_type);
    });
  }

  function renderMedia(offer, card) {
    var media = mediaItems(offer);
    if (!media.length) return;
    var strip = document.createElement('div');
    strip.className = 'media-strip';
    media.slice(0, 4).forEach(function (item, index) {
      var thumb = document.createElement('div');
      thumb.className = 'media-thumb';
      if (item.thumbnail_url) {
        var image = document.createElement('img');
        image.src = item.thumbnail_url;
        image.loading = 'lazy';
        image.alt = item.caption || titleOf(offer);
        image.addEventListener('error', function () {
          thumb.classList.add('is-placeholder');
          thumb.textContent = item.file_type || 'media';
          image.remove();
        });
        thumb.appendChild(image);
      } else {
        thumb.classList.add('is-placeholder');
        thumb.textContent = item.file_type || 'media';
      }
      if (index === 3 && media.length > 4) {
        var more = document.createElement('span');
        more.className = 'media-more';
        more.textContent = '+' + String(media.length - 4);
        thumb.appendChild(more);
      }
      strip.appendChild(thumb);
    });
    card.appendChild(strip);
  }

  function markerHtml(point, selected) {
    var visual = subjectVisualFor(point);
    var classes = [
      'rent-marker',
      'subject-marker',
      'subject-kind-' + visual.kind,
      selected ? 'is-selected' : '',
      visual.confirmed ? '' : 'is-unconfirmed'
    ].filter(Boolean).join(' ');
    var badge = visual.badge ? '<span class="subject-marker-badge">' + escapeHtml(visual.badge) + '</span>' : '';
    var label = escapeHtml((point.title || 'Прокат') + ': ' + subjectLabel(point));
    return (
      '<div class="' + classes + '" role="img" aria-label="' + label + '" title="' + label + '">' +
      '<span class="rent-marker-frame subject-shape-' + visual.shape + '"><span>R</span></span>' +
      badge +
      '</div>'
    );
  }

  function appendFallbackSubject(button, point) {
    var visual = subjectVisualFor(point);
    var marker = document.createElement('span');
    marker.className = 'fallback-subject subject-shape-' + visual.shape + (visual.confirmed ? '' : ' is-unconfirmed');
    marker.textContent = visual.badge || '';
    marker.setAttribute('aria-hidden', 'true');
    button.appendChild(marker);
  }

  function makeMarkerIcon(point, selected) {
    if (!window.L) return null;
    return window.L.divIcon({
      className: '',
      html: markerHtml(point, selected),
      iconSize: [34, 34],
      iconAnchor: [17, 17],
      popupAnchor: [0, -18]
    });
  }

  function initMap() {
    if (!window.L) {
      el.map.className = 'fallback-map';
      setMapError('Карта недоступна, список точек открыт ниже.');
      return;
    }
    state.map = window.L.map(el.map, {
      zoomControl: true,
      scrollWheelZoom: true,
      zoomSnap: state.groupMapMode ? 0.25 : 1,
      minZoom: state.groupMapMode ? -1 : 0,
      doubleClickZoom: !state.serviceMode
    }).setView(state.groupMapMode ? [0, 0] : MOSCOW, state.groupMapMode ? 0 : 10);
    el.map.addEventListener('pointerdown', dragGroupProfile, true);
    window.L.control.scale({ imperial: false }).addTo(state.map);
    if (state.map.attributionControl) state.map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
    window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      minZoom: state.groupMapMode ? -1 : 0,
      minNativeZoom: 0,
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    }).addTo(state.map);
    if (state.groupMapMode) initOsmVenues(state.map);
  }

  function initOsmVenues(map) {
    const leaflet = window.L;
    map.createPane('osmVenues').style.zIndex = '399';
    const layer = leaflet.layerGroup().addTo(map);
    const categories = [
      ['Площадка для мероприятий', { amenity: 'events_venue' }],
      ['Общественный центр', { amenity: 'community_centre' }],
      ['Центр искусств', { amenity: 'arts_centre' }],
      ['Танцевальный зал', { leisure: 'dance' }],
      ['Массажный салон', { shop: 'massage' }],
      ['Кафе с мероприятиями', { amenity: 'cafe', events_venue: 'yes' }],
    ];
    const icon = leaflet.divIcon({
      className: 'osm-venue-marker',
      iconSize: [48, 48],
      iconAnchor: [24, 24],
      html: '<span style="display:block;width:18px;height:18px;margin:15px;box-sizing:border-box;border:3px solid #553278;border-radius:50%;background:#fff" aria-hidden="true"></span>'
    });
    const cache = new Map();
    let shownKey = '';
    let timer;
    let loading = false;
    let nextRequestAt = 0;

    function viewport() {
      if (map.getZoom() < 14) return '';
      const bounds = map.getBounds();
      const south = Math.max(-90, Math.floor(bounds.getSouth() * 50) / 50);
      const north = Math.min(90, Math.ceil(bounds.getNorth() * 50) / 50);
      const west = Math.floor(bounds.getWest() * 50) / 50;
      const east = Math.ceil(bounds.getEast() * 50) / 50;
      return [south, leaflet.Util.wrapNum(west, [-180, 180]), north,
        leaflet.Util.wrapNum(east, [-180, 180], true)].map(value => value.toFixed(2)).join(',');
    }

    function show(bounds, elements) {
      const center = map.getCenter().lng;
      const key = `${bounds}/${Math.floor((center + 180) / 360)}`;
      if (key === shownKey) return;
      layer.clearLayers();
      const seen = new Set();
      for (const venue of elements) {
        const point = venue.type === 'node' ? venue : venue.center;
        if (!Number.isFinite(point?.lat) || !Number.isFinite(point?.lon)) continue;
        if (Number.isSafeInteger(venue.id)) {
          const id = `${venue.type}/${venue.id}`;
          if (seen.has(id)) continue;
          seen.add(id);
        }
        const category = categories.find(([, tags]) =>
          Object.entries(tags).every(([tag, value]) => venue.tags?.[tag] === value));
        const [label] = category || categories[0];
        const name = typeof venue.tags?.name === 'string' ? venue.tags.name.trim() : '';
        const popup = document.createElement('div');
        const title = document.createElement('strong');
        title.textContent = name || label;
        const source = document.createElement('div');
        source.textContent = name ? `${label} · OpenStreetMap` : 'OpenStreetMap';
        popup.append(title, source);
        const lon = point.lon + 360 * Math.round((center - point.lon) / 360);
        leaflet.marker([point.lat, lon], { pane: 'osmVenues', icon, alt: name || label, title: name || label })
          .bindPopup(popup).addTo(layer);
      }
      shownKey = key;
    }

    function update() {
      clearTimeout(timer);
      const bounds = viewport();
      const cached = cache.get(bounds);
      if (cached?.expires > Date.now()) {
        show(bounds, cached.elements);
        return;
      }
      if (shownKey) {
        layer.clearLayers();
        shownKey = '';
      }
      if (!bounds || loading) return;
      timer = setTimeout(async () => {
        if (viewport() !== bounds) return;
        loading = true;
        nextRequestAt = Date.now() + 4000;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 12000);
        try {
          const selectors = categories.map(([, tags]) => {
            const filters = Object.entries(tags).map(([key, value]) => `["${key}"="${value}"]`).join('');
            return `nwr${filters}(${bounds});`;
          });
          const query = `[out:json][timeout:5];(${selectors.join('')});out center 200;`;
          const response = await fetch(`https://maps.mail.ru/osm/tools/overpass/api/interpreter?data=${encodeURIComponent(query)}`, {
            credentials: 'omit', referrerPolicy: 'no-referrer', signal: controller.signal
          });
          if (!response.ok) return;
          const data = await response.json();
          if (!Array.isArray(data.elements) || data.remark) return;
          const elements = data.elements.slice(0, 200);
          cache.delete(bounds);
          cache.set(bounds, { elements, expires: Date.now() + 300000 });
          if (cache.size > 8) cache.delete(cache.keys().next().value);
          if (viewport() === bounds) show(bounds, elements);
        } catch {
          // The base map and its other layers stay available while Overpass is unavailable.
        } finally {
          clearTimeout(timeout);
          loading = false;
          if (viewport() !== bounds) update();
        }
      }, Math.max(750, nextRequestAt - Date.now()));
    }

    map.on('moveend', update);
    update();
  }

  function clearMarkers() {
    Object.keys(state.markers).forEach(function (uuid) {
      if (state.map) state.map.removeLayer(state.markers[uuid]);
    });
    state.markers = {};
    state.renderGroupMarkers = null;
    state.groupSearchPoints = null;
    state.renderGroupTrustLinks = null;
    if (!state.map) el.map.innerHTML = '';
  }

  function renderMap(points, center) {
    clearMarkers();
    var rentalPoints = points.filter(function (point) {
      return point.is_rental && point.rental_uuid && point.latitude && point.longitude;
    });
    if (state.viewportBounds) {
      rentalPoints = rentalPoints.filter(function (point) {
        var lat = Number(point.latitude);
        var lng = Number(point.longitude);
        return lat >= state.viewportBounds.lat_south &&
          lat <= state.viewportBounds.lat_north &&
          lng >= state.viewportBounds.lng_west &&
          lng <= state.viewportBounds.lng_east;
      });
    }
    if (!state.map) {
      rentalPoints.forEach(function (point) {
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'fallback-marker';
        button.dataset.uuid = point.rental_uuid;
        button.setAttribute('aria-label', (point.title || 'Прокат') + ': ' + subjectLabel(point));
        appendFallbackSubject(button, point);
        button.appendChild(document.createTextNode(point.title || 'Прокат'));
        button.addEventListener('click', function () {
          selectOffer(point.rental_uuid, true);
        });
        el.map.appendChild(button);
      });
      return;
    }

    var bounds = [];
    rentalPoints.forEach(function (point) {
      var latLng = [Number(point.latitude), Number(point.longitude)];
      var marker = window.L.marker(latLng, {
        title: (point.title || 'Прокат') + ': ' + subjectLabel(point),
        icon: makeMarkerIcon(point, point.rental_uuid === state.selectedUuid)
      });
      marker.addTo(state.map);
      if (point.popup) marker.bindPopup(point.popup);
      marker.on('click', function () {
        selectOffer(point.rental_uuid, true);
      });
      state.markers[point.rental_uuid] = marker;
      bounds.push(latLng);
    });
    renderServiceOwnPoint();
    if (bounds.length) {
      state.map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
    } else if (center && center.length === 2) {
      state.map.setView(center, 10);
    }
  }

  function renderTags(offer, card) {
    var types = offer.equipment_types || [];
    if (!types.length) return;
    var row = document.createElement('div');
    row.className = 'tag-row';
    types.forEach(function (type) {
      var tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = equipmentLabel(type);
      row.appendChild(tag);
    });
    card.appendChild(row);
  }

  function appendMeta(grid, label, valueText) {
    var node = document.createElement('div');
    node.className = 'meta';
    var strong = document.createElement('strong');
    strong.textContent = label + ': ';
    node.appendChild(strong);
    node.appendChild(document.createTextNode(valueText || ''));
    grid.appendChild(node);
  }

  function renderListings(offers) {
    el.listingList.innerHTML = '';
    el.resultCount.textContent = String(offers.length);
    offers.forEach(function (offer) {
      var card = document.createElement('article');
      card.className = 'listing-card';
      card.dataset.uuid = offer.uuid;
      card.tabIndex = 0;

      renderMedia(offer, card);

      var title = document.createElement('h3');
      title.textContent = titleOf(offer);
      card.appendChild(title);

      if (offer.description_text) {
        var description = document.createElement('p');
        description.className = 'meta';
        description.textContent = offer.description_text;
        card.appendChild(description);
      }

      var meta = document.createElement('div');
      meta.className = 'meta-grid';
      appendMeta(meta, 'Цена', formatPrice(offer));
      appendMeta(meta, 'Доступность', formatAvailability(offer));
      appendMeta(meta, 'Адрес', offer.address || 'Не указан');
      appendMeta(meta, 'Владелец', (offer.owner && offer.owner.first_name) || 'Doverabot');
      card.appendChild(meta);
      renderTags(offer, card);

      var actions = document.createElement('div');
      actions.className = 'card-actions';
      var book = document.createElement('a');
      book.className = 'card-link';
      book.href = telegramUrl(offer);
      book.target = '_blank';
      book.rel = 'noopener';
      book.textContent = 'Забронировать';
      var contact = document.createElement('a');
      contact.className = 'card-link secondary';
      contact.href = telegramUrl(offer);
      contact.target = '_blank';
      contact.rel = 'noopener';
      contact.textContent = 'Написать';
      actions.appendChild(book);
      actions.appendChild(contact);
      card.appendChild(actions);

      card.addEventListener('click', function (event) {
        if (event.target.closest && event.target.closest('a')) return;
        selectOffer(offer.uuid, true);
      });
      card.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          selectOffer(offer.uuid, true);
        }
      });
      el.listingList.appendChild(card);
    });
  }

  function selectOffer(uuid, fromUser) {
    state.selectedUuid = uuid || '';
    updateUrlState();
    document.querySelectorAll('.listing-card').forEach(function (card) {
      var selected = card.dataset.uuid === state.selectedUuid;
      card.classList.toggle('is-selected', selected);
      if (selected && fromUser) card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
    document.querySelectorAll('.fallback-marker').forEach(function (marker) {
      marker.classList.toggle('is-selected', marker.dataset.uuid === state.selectedUuid);
    });
    Object.keys(state.markers).forEach(function (markerUuid) {
      var point = state.points.find(function (item) {
        return item.rental_uuid === markerUuid;
      }) || {};
      state.markers[markerUuid].setIcon(makeMarkerIcon(point, markerUuid === state.selectedUuid));
    });
    var marker = state.markers[state.selectedUuid];
    if (marker && fromUser) {
      marker.openPopup();
      state.map.panTo(marker.getLatLng());
    }
    if (fromUser) setSheetExpanded(true);
  }

  function offerMatchesSelected(offers) {
    if (!state.selectedUuid) return true;
    return offers.some(function (offer) {
      return offer.uuid === state.selectedUuid;
    });
  }

  async function ensureSelectedOffer(offers) {
    if (!state.selectedUuid || offerMatchesSelected(offers)) return offers;
    var params = viewerParams();
    params.uuid = state.selectedUuid;
    var response = await apiGet('/api/rental/offer/', params);
    if (!response.ok || !response.data || !response.data.offer) return offers;
    return [response.data.offer].concat(offers);
  }

  function currentMapBounds() {
    if (!state.map) return null;
    var bounds = state.map.getBounds();
    return {
      lat_south: Number(bounds.getSouth().toFixed(6)),
      lat_north: Number(bounds.getNorth().toFixed(6)),
      lng_west: Number(bounds.getWest().toFixed(6)),
      lng_east: Number(bounds.getEast().toFixed(6))
    };
  }

  function setSheetExpanded(expanded) {
    state.sheetExpanded = Boolean(expanded);
    el.listPane.classList.toggle('is-expanded', state.sheetExpanded);
    el.listPane.classList.toggle('is-collapsed', !state.sheetExpanded);
    el.sheetToggle.setAttribute('aria-expanded', state.sheetExpanded ? 'true' : 'false');
    el.sheetToggle.textContent = state.sheetExpanded ? 'Свернуть' : 'Список';
  }

  function responseMessage(response, fallback) {
    if (!response) return fallback;
    if (response.data && response.data.message) return response.data.message;
    if (response.status) return fallback + ' (' + response.status + ')';
    return fallback;
  }

  async function loadRentals() {
    setLoading(true);
    setMessage('Загрузка объявлений...', false);
    var errorTarget = mapLoadErrorTarget();
    updateUrlState();
    try {
      var results = await Promise.all([
        apiGet('/api/rental/search/', searchParams()),
        apiGet('/api/user/points/', pointParams())
      ]);
      var search = results[0];
      var points = results[1];
      if (!search.ok) throw search;
      if (!points.ok) throw points;

      state.offers = await ensureSelectedOffer((search.data && search.data.offers) || []);
      state.points = (points.data && points.data.points) || [];
      window.clearMiniAppError(errorTarget);
      setMapStatus('');
      renderListings(state.offers);
      renderMap(state.points, [
        Number(points.data && points.data.lat_avg) || MOSCOW[0],
        Number(points.data && points.data.lng_avg) || MOSCOW[1]
      ]);
      if (state.offers.length) {
        setMessage('', false);
        if (!state.selectedUuid) state.selectedUuid = state.offers[0].uuid;
        selectOffer(state.selectedUuid, false);
        if (state.viewportBounds) setMapStatus('Показана выбранная область карты.');
      } else if (state.auth && state.auth.user_uuid) {
        setMessage('По этим фильтрам объявлений нет.', false);
        setMapStatus('Нет точек в выбранной области.');
      } else {
        setMessage('Авторизуйтесь через Telegram, чтобы увидеть доступные объявления.', false);
      }
      if (search.data && search.data.clarification) {
        setMessage('Уточните тип снаряжения в фильтре.', false);
      }
    } catch (error) {
      setMessage('', false);
      window.showMiniAppError(errorTarget, {
        title: 'Не удалось загрузить прокат',
        operation: 'Загрузка карты проката',
        error: error,
        retry: loadRentals
      });
    } finally {
      setLoading(false);
    }
  }

  async function loadBotData() {
    var response = await apiGet('/api/get_bot_data/', {});
    if (response.ok && response.data && response.data.username) {
      state.botUsername = response.data.username;
      el.botLink.href = 'https://t.me/' + encodeURIComponent(state.botUsername);
      return state.botUsername;
    }
  }

  function serviceCoordinates(value) {
    if (!value || value.latitude === null || value.latitude === undefined ||
        value.longitude === null || value.longitude === undefined ||
        value.latitude === '' || value.longitude === '') return null;
    var latitude = Number(value.latitude);
    var longitude = Number(value.longitude);
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude) ||
        latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) return null;
    return [latitude, longitude];
  }

  function serviceAuthRequest(path, options) {
    options = options || {};
    options.auth_token = state.auth && state.auth.auth_token;
    return window.api_request(apiUrl(path), options);
  }

  function saveDatingProfilePoint(point) {
    return datingRequest('/api/profile', {
      method: 'PUT', json: Object.assign({ uuid: state.auth.user_uuid }, point)
    });
  }

  function saveDatingProfileDetails(details) {
    var data = Object.assign({}, details);
    if (data.gender) data.gender = data.gender === 'female' ? 'f' : 'm';
    if (data.dob) data.dob = data.dob.split('-').reverse().join('.');
    return saveDatingProfilePoint(data);
  }

  async function datingRequest(path, options) {
    if (!state.auth || !state.auth.auth_token) throw new Error('Откройте знакомства из Telegram.');
    var result = await serviceAuthRequest(path, options);
    if (!result.ok) {
      var error = new Error('Не удалось выполнить действие.');
      error.status = result.httpStatus || result.status;
      error.errorType = result.errorType;
      throw error;
    }
    return result.data;
  }

  function subscribeDating(refresh, authPromise) {
    var url = apiUrl('/api/group/map/live/');
    if (url.protocol !== 'https:' || !window.WebSocket) return;
    url.protocol = 'wss:';
    var socket, retry, stopped, token;

    function connect() {
      if (stopped || !token) return;
      socket = new window.WebSocket(url.href);
      socket.onopen = function () {
        socket.send(JSON.stringify({type: 'dating', token: token}));
      };
      socket.onmessage = function (event) {
        var message;
        try { message = JSON.parse(event.data); } catch { return; }
        if (message.type === 'refresh' || message.type === 'subscribed') refresh();
      };
      socket.onclose = function () {
        if (!stopped) retry = window.setTimeout(connect, 5000);
      };
    }

    Promise.resolve(authPromise || state.auth).then(function (auth) {
      token = auth && auth.auth_token;
      connect();
    }).catch(function () {});

    return function () {
      stopped = true;
      window.clearTimeout(retry);
      if (socket) socket.close();
    };
  }

  function serviceBoundsParams() {
    if (!state.map) return {};
    var bounds = state.map.getBounds();
    var rawWest = Number(bounds.getWest());
    var rawEast = Number(bounds.getEast());
    var west = -180;
    var east = 180;
    if (rawEast - rawWest < 360) {
      west = ((rawWest + 180) % 360 + 360) % 360 - 180;
      east = ((rawEast + 180) % 360 + 360) % 360 - 180;
      west = Number(west.toFixed(6));
      east = Number(east.toFixed(6));
    }
    return {
      south: Number(Math.max(-90, Math.min(90, bounds.getSouth())).toFixed(6)),
      west: west,
      north: Number(Math.max(-90, Math.min(90, bounds.getNorth())).toFixed(6)),
      east: east
    };
  }

  function updateServiceUrl() {
    if (!window.history || !window.history.replaceState || !state.map) return;
    var center = state.map.getCenter();
    var url = new URL(window.location.href);
    url.searchParams.set('service', 'on');
    url.searchParams.set('service_lat', center.lat);
    url.searchParams.set('service_lng', center.lng);
    url.searchParams.set('service_zoom', state.map.getZoom());
    window.history.replaceState(window.history.state, document.title, url.toString());
  }

  function shareRentalUrl() {
    var url = new URL(window.location.pathname, window.location.origin);
    var current = new URLSearchParams(window.location.search);
    FILTER_KEYS.concat(BOUNDS_KEYS).forEach(function (key) {
      if (current.has(key)) url.searchParams.set(key, current.get(key));
    });
    return url.toString();
  }

  function shareServiceUrl() {
    var url = new URL(window.location.pathname, window.location.origin);
    var current = new URLSearchParams(window.location.search);
    ['service', 'participants', 'offer_sid', 'service_lat', 'service_lng', 'service_zoom'].forEach(function (key) {
      if (current.has(key)) url.searchParams.set(key, current.get(key));
    });
    return url.toString();
  }

  function displayOfferAddress(address) {
    var text = String(address || '').trim();
    return /^\(?\s*[+-]?\d{1,3}(?:\.\d+)?\s*[,;]\s*[+-]?\d{1,3}(?:\.\d+)?\s*\)?$/.test(text) ? '' : text;
  }

  function proposalPopup(offer) {
    var item = document.createElement('div');
    item.className = 'service-popup-offer';
    if (offer.photo_url) {
      var photo = document.createElement('img');
      photo.className = 'service-popup-photo';
      photo.src = offer.photo_url;
      photo.alt = '';
      photo.loading = 'lazy';
      photo.addEventListener('error', function () { photo.hidden = true; });
      item.appendChild(photo);
    }
    var title = document.createElement('strong');
    title.textContent = offer.title || 'Новое предложение';
    item.appendChild(title);
    if (offer.kind === 'offer') {
      if (state.botUsername && offer.uuid) {
        var legacy = document.createElement('a');
        legacy.href = 'https://t.me/' + encodeURIComponent(state.botUsername) + '?start=offer-' + encodeURIComponent(offer.uuid);
        legacy.target = '_blank';
        legacy.rel = 'noopener';
        legacy.textContent = 'Открыть предложение';
        item.appendChild(legacy);
      } else {
        var unavailable = document.createElement('p');
        unavailable.textContent = 'Открыть предложение сейчас невозможно.';
        item.appendChild(unavailable);
      }
      return item;
    }
    if (offer.kind === 'rental') {
      var rental = document.createElement('a');
      rental.href = telegramUrl(offer);
      rental.target = '_blank';
      rental.rel = 'noopener';
      rental.textContent = 'Открыть предложение';
      item.appendChild(rental);
      return item;
    }
    var advance = document.createElement('p');
    advance.textContent = 'Аванс: ' + (offer.advance_amount || 'не указан') + ' ₽';
    item.appendChild(advance);
    var address = displayOfferAddress(offer.address);
    if (address) {
      var addressNode = document.createElement('p');
      addressNode.textContent = address;
      item.appendChild(addressNode);
    }
    var link = document.createElement('button');
    link.className = 'service-popup-action';
    link.textContent = 'Открыть предложение';
    link.type = 'button';
    link.addEventListener('click', async function () {
      if (link.disabled) return;
      if (!state.auth || !state.auth.auth_token) {
        setMapStatus('Войдите и откройте Telegram, чтобы получить предложение.');
        return;
      }
      link.disabled = true;
      setMapStatus('Отправляем предложение в Telegram…');
      try {
        var response = await serviceAuthRequest('/api/service/send/', {
          method: 'POST', json: { offer_sid: offer.offer_sid }
        });
        if (response && response.ok && response.data && response.data.sent === true) {
          setMapStatus('Предложение отправлено в Telegram');
          return;
        }
        setMapError('Не удалось отправить предложение. Проверьте список отправленных предложений перед повторной отправкой.', response);
        link.disabled = mapWriteOutcomeUncertain(response);
        return;
      } catch (_error) {
        setMapError('Не удалось отправить предложение. Проверьте список отправленных предложений перед повторной отправкой.', _error);
        link.disabled = mapWriteOutcomeUncertain(_error);
        return;
      }
      link.disabled = false;
    });
    item.appendChild(link);
    return item;
  }

  function servicePopup(offers) {
    var popup = document.createElement('div');
    offers.forEach(function (offer) { popup.appendChild(proposalPopup(offer)); });
    return popup;
  }

  function renderServiceMarkers(offers) {
    state.serviceMarkers.forEach(function (marker) {
      if (state.map) state.map.removeLayer(marker);
    });
    state.serviceMarkers = [];
    if (!state.map) el.map.innerHTML = '';
    var groups = {};
    offers.forEach(function (offer) {
      var coords = serviceCoordinates(offer);
      if (!coords) return;
      var key = coords[0] + ',' + coords[1];
      if (!groups[key]) groups[key] = { coords: coords, offers: [] };
      groups[key].offers.push(offer);
    });
    Object.keys(groups).forEach(function (key) {
      var group = groups[key];
      if (!state.map) return;
      var marker = window.L.marker(group.coords, {
        title: group.offers.map(function (offer) { return offer.title || 'Новое предложение'; }).join(', ')
      }).addTo(state.map);
      marker.bindPopup(servicePopup(group.offers));
      state.serviceMarkers.push(marker);
    });
    renderServiceOwnPoint();
  }

  async function loadServiceProfile(onFailure) {
    if (!state.auth || !state.auth.auth_token || !state.auth.user_uuid) return false;
    var response = await serviceAuthRequest('/api/profile', { params: { uuid: state.auth.user_uuid } });
    var profile = response.data && (response.data.profile || response.data);
    if (!response.ok) {
      if (response.status === 401 || response.status === 403) {
        state.serviceWriteDenied = true;
        el.serviceSetPoint.hidden = el.serviceSetPoint.disabled = true;
        el.serviceCandidatePin.hidden = true;
      }
      if (onFailure) onFailure(response);
      return false;
    }
    if (!profile) return false;
    state.serviceWriteDenied = false;
    state.serviceOwnProfile = profile;
    state.serviceOwnPoint = serviceCoordinates(profile) ? profile : null;
    el.profilePointShow.hidden = !state.serviceOwnPoint;
    renderServiceOwnPoint();
    window.clearMiniAppError(el.profilePointInfo);
    setText(el.profilePointInfo, '');
    el.profilePointControl.hidden = false;
    setText(el.profilePointEdit.firstElementChild || el.profilePointEdit,
      state.serviceOwnPoint && !state.groupMapMode ? 'Я' : 'Указать мою точку');
    el.profilePointEdit.classList.toggle('primary', !state.serviceOwnPoint);
    el.profilePointEdit.classList.toggle('secondary', Boolean(state.serviceOwnPoint));
    return true;
  }

  var sharedMapPointPicker;
  function mapPointPicker() {
    if (!sharedMapPointPicker) sharedMapPointPicker = window.createMapPointPicker({
      map: function () { return state.map; },
      setPicker: function (picker) { state.mapPointPicker = picker; },
      classList: document.body.classList, className: 'map-point-picking',
      elements: { panel: el.mapPointPicker, pin: el.serviceCandidatePin, save: el.mapPointSave, locate: el.mapPointLocate,
        cancel: el.mapPointCancel, remove: el.mapPointRemove, status: el.mapPointStatus, toast: el.mapPointToast },
      allowRequiredClose: function () { return state.serviceWriteDenied; },
      onOpen: function () {
        document.body.classList.toggle('evening-picking', Boolean(state.mapPointPicker.options.evening));
        state.profilePointMenuOpen = false;
        el.profilePointMenu.hidden = true;
        el.serviceControls.hidden = true;
        el.mapMenuButton.setAttribute('aria-expanded', 'false');
        el.mapMenuButton.setAttribute('aria-label', 'Открыть меню карты');
        el.profilePointButton.setAttribute('aria-expanded', 'false');
      },
      onClose: function (picker) {
        document.body.classList.remove('evening-picking');
        if (state.groupMapMode) el.profilePointMenu.hidden = false;
        var target = picker.focus && picker.focus.offsetParent ? picker.focus :
          state.groupMapMode ? (el.profilePointEdit.hidden ? el.groupMapFilterToggle || el.mapMenuButton : el.profilePointEdit) :
            state.serviceMode ? el.mapMenuButton : el.profilePointButton;
        target.focus();
        if (state.serviceParticipantRoster) updateParticipantControls(state.serviceParticipantRoster);
      }
    });
    return sharedMapPointPicker;
  }
  function openMapPointPicker(options) {
    el.profilePointShow.hidden = !options.personalPoint || !serviceCoordinates(state.serviceOwnPoint);
    mapPointPicker().open(options);
  }
  function closeMapPointPicker(restore) { mapPointPicker().close(restore); }
  function writeMapPoint(remove) { return mapPointPicker().write(remove); }

  function openProfilePointPicker(options) {
    options = options || {};
    if (options.onSave && state.mapPointPicker) return;
    if (!state.map || !state.auth || !state.auth.auth_token || !state.auth.user_uuid || state.serviceWriteDenied) return;
    var coords = options.coords || serviceCoordinates(state.serviceOwnPoint);
    var pointWriteUncertain = false;
    if (options.onSave) state.map.closePopup();
    openMapPointPicker({
      coords: coords, remove: options.onSave ? false : Boolean(coords), personalPoint: true, keepCenter: options.onSave ? !coords : true,
      onCancel: options.onCancel,
      required: !options.onSave && state.groupMapMode && !coords, requiredAfterRemove: state.groupMapMode,
      info: state.groupMapMode ? 'Ваша точка будет видна другим участникам.' : '',
      write: async function (remove, point) {
        var response = null;
        var alreadySaved = false;
        if (pointWriteUncertain) {
          var profileRead = await serviceAuthRequest('/api/profile', { params: { uuid: state.auth.user_uuid } });
          if (profileRead.status === 401 || profileRead.status === 403) {
            response = profileRead;
          } else {
            if (!profileRead.ok || !profileRead.data) throw profileRead;
            var profile = profileRead.data.profile || profileRead.data;
            if (!profile || typeof profile !== 'object') throw new Error('profile state unavailable');
            var currentPoint = serviceCoordinates(profile);
            alreadySaved = remove ? !currentPoint : currentPoint && currentPoint[0] === Number(point.latitude) && currentPoint[1] === Number(point.longitude);
            pointWriteUncertain = false;
          }
        }
        if (!alreadySaved && !response) {
          pointWriteUncertain = true;
          response = await serviceAuthRequest('/api/profile', { method: 'PUT', json: Object.assign({ uuid: state.auth.user_uuid }, remove ? { latitude: null, longitude: null } : point) });
          if (response.status >= 400 && response.status < 500) pointWriteUncertain = false;
        }
        if (response && (response.status === 401 || response.status === 403)) {
          pointWriteUncertain = false;
          state.serviceWriteDenied = true;
          if (!state.serviceParticipantsMode) el.serviceSetPoint.hidden = el.serviceSetPoint.disabled = true;
          el.profilePointEdit.hidden = true;
          state.mapPointPicker.busy = false;
          closeMapPointPicker(true);
          setText(el.profilePointInfo, 'Нет доступа к изменению личной точки.');
          setMapError('Нет доступа для сохранения точки.', response);
          return;
        }
        if (response && !response.ok) throw response;
        pointWriteUncertain = false;
        if (state.groupScope) {
          state.groupRequestId = (state.groupRequestId || 0) + 1;
        }
        if (state.groupData && state.groupData.nodes) {
          var index = state.groupData.nodes.findIndex(function (node) { return node.uuid === state.auth.user_uuid; });
          if (index >= 0) {
            var ownNode = state.groupData.nodes[index];
            (state.groupData.links || []).forEach(function (link, linkIndex) {
              if (String(link.source) !== String(ownNode.id) && String(link.target) !== String(ownNode.id)) return;
              ['link-', 'arrow-'].forEach(function (prefix) {
                var key = prefix + linkIndex;
                if (state.markers[key]) { state.map.removeLayer(state.markers[key]); delete state.markers[key]; }
              });
            });
            Object.assign(ownNode, remove ? { latitude: null, longitude: null } : point);
            if (!remove && state.renderGroupMarkers) state.renderGroupMarkers();
          }
        }
        state.serviceOwnPoint = remove ? null : Object.assign({}, state.serviceOwnProfile, point);
        el.profilePointEdit.hidden = Boolean(state.serviceOwnPoint) || !state.auth || !state.auth.auth_token;
        el.profilePointShow.hidden = !state.serviceOwnPoint;
        if (!state.groupScope || remove || state.groupEveningVisible) renderServiceOwnPoint();
        if (state.groupMapMode) {
          el.profilePointMenu.hidden = !state.serviceOwnPoint;
          if (remove) {
            state.groupRequestId = (state.groupRequestId || 0) + 1;
            el.groupLoadProgress.hidden = true;
            el.groupPointsRetry.hidden = true;
            clearMarkers();
            state.groupSphereData = state.groupData = { nodes: [], links: [] };
            if (el.groupFilterCounts) el.groupFilterCounts();
            $('groupFit').hidden = true;
            watchGroupPoints([]);
          }
        }
        setText(el.profilePointEdit.firstElementChild || el.profilePointEdit,
          state.serviceOwnPoint && !state.groupMapMode ? 'Я' : 'Указать мою точку');
        el.profilePointEdit.classList.toggle('primary', !state.serviceOwnPoint);
        el.profilePointEdit.classList.toggle('secondary', Boolean(state.serviceOwnPoint));
        setText(el.profilePointInfo, '');
        if (state.serviceMode && !state.groupScope && !state.serviceParticipantsMode) {
          setText(el.serviceSetPoint, state.serviceOwnPoint ? 'Изменить точку' : 'Указать точку');
          setText(el.serviceOwnPointInfo, state.serviceOwnPoint ? 'Точка сохранена' : 'Ваша точка ещё не указана.');
          updateServiceUrl();
        }
        if (options.onSave) options.onSave(point);
      },
      refresh: state.groupScope ? function () {
        renderServiceOwnPoint();
        if (!state.groupEveningVisible && !document.body.classList.contains('dating-map-active')) return loadGroupPoints(false);
      } : null
    });
    var picker = state.mapPointPicker;
    return function () { if (state.mapPointPicker === picker) closeMapPointPicker(false); };
  }

  function bindProfilePointControls() {
    if (state.profileControlsBound) return;
    state.profileControlsBound = true;
    el.profilePointButton.addEventListener('click', function () {
      if (state.mapPointPicker) return;
      if (state.profilePointMenuOpen) {
        state.profilePointMenuOpen = false;
        el.profilePointMenu.hidden = true;
        el.profilePointButton.setAttribute('aria-expanded', 'false');
        (state.groupChatId ? el.mapMenuButton : el.profilePointButton).focus();
        return;
      }
      state.profilePointMenuOpen = true;
      el.profilePointMenu.hidden = false;
      el.profilePointButton.setAttribute('aria-expanded', 'true');
      (state.groupChatId && el.profilePointEdit.hidden ?
        (el.groupProfileRetry.hidden ? el.profilePointButton : el.groupProfileRetry) : el.profilePointEdit).focus();
    });
    el.profilePointShow.addEventListener('click', function () {
      var coords = serviceCoordinates(state.serviceOwnPoint);
      if (coords && state.map) state.map.setView(coords, state.map.getZoom());
    });
    el.profilePointEdit.addEventListener('click', openProfilePointPicker);
    el.profilePointMenu.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !state.mapPointPicker && !state.groupMapMode) {
        state.profilePointMenuOpen = false;
        el.profilePointMenu.hidden = true;
        el.profilePointButton.setAttribute('aria-expanded', 'false');
        (state.groupChatId ? el.mapMenuButton : el.profilePointButton).focus();
        if (state.groupChatId) {
          el.mapMenuButton.setAttribute('aria-expanded', 'false');
          el.mapMenuButton.setAttribute('aria-label', 'Открыть меню карты');
        }
      }
    });
  }

  function ownPointPane() {
    if (!state.map.getPane('ownPoint')) state.map.createPane('ownPoint').style.zIndex = '625';
    return 'ownPoint';
  }

  function fitMapPoints(bounds) {
    if (!bounds.length) return;
    if (bounds.every(function (coords) { return coords[0] === bounds[0][0] && coords[1] === bounds[0][1]; })) {
      state.map.setView(bounds[0], 16, { animate: false });
    } else {
      state.map.fitBounds(bounds, { padding: [64, 64], maxZoom: 16, animate: false });
    }
  }

  function withServiceOwnPoint(bounds) {
    var ownPoint = state.serviceOwnMarker && state.serviceOwnMarker.getLatLng();
    if (!ownPoint || bounds.some(function (coords) { return coords[0] === ownPoint.lat && coords[1] === ownPoint.lng; })) return bounds;
    return [[ownPoint.lat, ownPoint.lng]].concat(bounds);
  }

  function separateOwnMarker(map, ownMarker, spots, moveSpot) {
    var ownPoint = ownMarker.getLatLng(), centerPoint = map.getCenter();
    var ownPixel = map.project([ownPoint.lat, ownPoint.lng]);
    var mapCenter = map.project([centerPoint.lat, centerPoint.lng]), mapSize = map.getSize();
    var nearEdge = Math.abs(mapCenter.x - ownPixel.x) > mapSize.x / 2 - 96 ||
      Math.abs(mapCenter.y - ownPixel.y) > mapSize.y / 2 - 96;
    var firstAngle = nearEdge ? Math.atan2(mapCenter.y - ownPixel.y, mapCenter.x - ownPixel.x) : -Math.PI / 2;
    spots.forEach(function (spot) {
      if (spot.fixed || Math.abs(spot.pixel.x - ownPixel.x) >= spot.halfWidth + 24 ||
          Math.abs(spot.pixel.y - ownPixel.y) >= 48) return;
      // Move only the display anchor, keeping cluster membership and source coordinates.
      for (var slot = 0; ; slot++) {
        var angle = firstAngle + (slot % 8) * Math.PI / 4;
        var radius = (Math.floor(slot / 8) + 1) * (spot.halfWidth + 48);
        var candidate = { x: ownPixel.x + radius * Math.cos(angle), y: ownPixel.y + radius * Math.sin(angle) };
        if (spots.some(function (other) {
          return other !== spot && Math.abs(candidate.x - other.pixel.x) < spot.halfWidth + other.halfWidth &&
            Math.abs(candidate.y - other.pixel.y) < 48;
        })) continue;
        var displayed = map.unproject(candidate);
        moveSpot(spot, [displayed.lat, displayed.lng]);
        spot.pixel = candidate;
        break;
      }
    });
  }

  function renderServiceOwnPoint() {
    var ownPoint = state.serviceOwnPoint;
    if (!ownPoint && !state.serviceOwnProfile && state.groupMapMode && state.auth && state.auth.user_uuid && state.groupData) {
      ownPoint = state.groupData.nodes.find(function (node) { return node.uuid === state.auth.user_uuid; });
    }
    var datingActive = document.body.classList.contains('dating-map-active');
    if (!ownPoint && !state.serviceOwnProfile && datingActive) ownPoint = state.datingOwnPoint;
    var coords = serviceCoordinates(ownPoint);
    if (!state.map) return;
    if (state.groupMapMode && coords) {
      if (datingActive) $('groupFit').hidden = false;
      coords[1] += 360 * Math.round((state.map.getCenter().lng - coords[1]) / 360);
      if (state.serviceOwnMarker) {
        state.serviceOwnMarker.setLatLng(coords);
        return;
      }
    }
    if (state.serviceOwnMarker) state.map.removeLayer(state.serviceOwnMarker);
    state.serviceOwnMarker = null;
    if (!coords) return;
    var duplicateMeeting = !state.groupMapMode && state.serviceParticipantsMode && state.serviceParticipantRoster &&
      (state.serviceParticipantRoster.participants || []).some(function (node) {
        return node.is_viewer && serviceCoordinates(node.meeting_point) &&
          serviceCoordinates(node.meeting_point).join(',') === coords.join(',');
      });
    if (duplicateMeeting) return;
    var pane = state.groupMapMode ? 'profilePoint' : ownPointPane();
    if (!state.map.getPane(pane)) state.map.createPane(pane).style.zIndex = '626';
    state.serviceOwnMarker = window.L.marker(coords, {
      pane: pane,
      icon: state.groupMapMode ? participantMarkerIcon(ownPoint, '', true) : window.L.divIcon({ className: 'service-own-point', html: 'вы', iconSize: [20, 20], iconAnchor: [10, 10] }),
      title: state.groupMapMode ? 'Вы' : 'Ваша точка'
    }).addTo(state.map);
    state.serviceOwnMarker.bindPopup(state.groupMapMode ? groupOwnPointPopup : 'Ваша точка');
    if (datingActive && !state.groupMapInteracted) state.map.panTo(state.serviceOwnMarker.getLatLng());
  }

  function setServiceSelectedInfo(selected) {
    if (!state.serviceOfferSid) return;
    if (!selected) {
      setText(el.serviceSelectedInfo, 'Предложение недоступно для просмотра.');
      return;
    }
    var parts = [selected.title || 'Новое предложение'];
    var address = displayOfferAddress(selected.address);
    if (address) parts.push(address);
    if (selected.location_missing) parts.push('У предложения не указано место на карте.');
    setText(el.serviceSelectedInfo, parts.join(' · '));
  }

  function participantGenderLabel(gender) {
    return gender === 'm' ? 'Мужчина' : gender === 'f' ? 'Женщина' : 'Пол не указан';
  }

  function participantId(node) {
    var id = node && (node.uuid || node.user_uuid || node.id);
    return id == null || id === '' ? '' : String(id);
  }

  function participantPopup(nodes, highlightedId) {
    var popup = document.createElement('div');
    nodes.forEach(function (node) {
      var item = document.createElement('div');
      item.className = 'service-popup-offer';
      if (highlightedId && participantId(node) === highlightedId) item.className += ' is-search-selected';
      var title = document.createElement('strong');
      title.textContent = node.first_name || 'Участник';
      item.appendChild(title);
      var detail = document.createElement('p');
      detail.textContent = (node.is_executor ? 'Исполнитель' : 'Подтверждённый участник') + ' · ' +
        participantGenderLabel(node.gender);
      item.appendChild(detail);
      popup.appendChild(item);
    });
    return popup;
  }

  function participantAvatar(node) {
    var avatar = document.createElement('div');
    avatar.className = 'service-participant-avatar';
    var image = document.createElement('img');
    image.alt = '';
    var fallback = document.createElement('span');
    fallback.className = 'service-participant-fallback';
    fallback.hidden = false;
    fallback.textContent = Array.from((node.first_name || '').trim().split(/\s+/).slice(0, 2), function (name) {
      return Array.from(name)[0] || '';
    }).join('').toUpperCase() || '?';
    avatar.appendChild(image);
    avatar.appendChild(fallback);
    image.hidden = true;
    if (node.photo) {
      image.addEventListener('load', function () {
        image.hidden = false;
        fallback.hidden = true;
      });
      image.src = node.photo;
    }
    return avatar;
  }

  function participantMarkerIcon(node, genderClass, isOwnMeeting) {
    var size = state.groupMapMode ? 48 : 30;
    return window.L.divIcon({ className: 'service-participant-point ' + genderClass + (isOwnMeeting ? ' is-viewer-own' : ''),
      html: isOwnMeeting ? (state.groupMapMode ? 'Вы' : 'вы') : participantAvatar(node),
      iconSize: [size, size], iconAnchor: [size / 2, size / 2] });
  }

  function dragGroupProfile(event) {
    if (!event.isPrimary || event.button !== 0 || event.target.closest('a, button, input, select, textarea, [role="button"]')) return;
    if (event.target.closest('.group-point-roster')) return;
    var popup = event.target.closest('.leaflet-popup-content-wrapper');
    if (!popup || !popup.querySelector('.group-profile-card')) return;
    var x = event.clientX, y = event.clientY;
    function move(pointer) {
      if (pointer.pointerId !== event.pointerId) return;
      state.map.panBy([x - pointer.clientX, y - pointer.clientY], { animate: false });
      x = pointer.clientX;
      y = pointer.clientY;
    }
    function finish(pointer) {
      if (pointer.pointerId !== event.pointerId) return;
      popup.removeEventListener('pointermove', move);
      popup.removeEventListener('lostpointercapture', finish);
    }
    event.preventDefault();
    popup.setPointerCapture(event.pointerId);
    popup.addEventListener('pointermove', move);
    popup.addEventListener('lostpointercapture', finish);
  }

  function groupOwnPointPopup(editPoint) {
    var card = document.createElement('div');
    card.className = 'group-profile-card';
    var profile = state.serviceOwnProfile || state.serviceOwnPoint || {};
    var avatar = participantAvatar({ first_name: profile.first_name || profile.title, photo: profile.photo || profile.icon });
    avatar.classList.add('group-profile-avatar');
    var name = document.createElement('strong');
    name.textContent = profile.first_name || profile.title || 'Вы';
    card.append(avatar, name);
    if (state.serviceOwnMarker) {
      var center = document.createElement('button');
      center.type = 'button';
      center.className = 'group-profile-center';
      center.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></svg>';
      center.title = 'Показать мою точку на карте';
      center.setAttribute('aria-label', center.title);
      center.addEventListener('click', function () {
        var marker = state.serviceOwnMarker;
        if (!marker) return;
        state.groupMapInteracted = true;
        var point = marker.getLatLng();
        state.map.setView([point.lat, point.lng], Math.max(state.map.getZoom(), 15), { animate: false });
      });
      card.appendChild(center);
    }
    var edit = document.createElement('button');
    edit.type = 'button';
    edit.textContent = 'Изменить мою точку';
    edit.addEventListener('click', typeof editPoint === 'function' ? editPoint : openProfilePointPicker);
    card.appendChild(edit);
    return card;
  }

  function appendMeetupMarks(parent, values, fields, write, read) {
    var status = document.createElement('span');
    status.setAttribute('role', 'status');
    var writeUncertain = false;
    var buttons = fields.map(function (field) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'button secondary meetup-mark';
      button.textContent = field[1];
      button.setAttribute('aria-pressed', String(values[field[0]] === true));
      button.addEventListener('click', async function () {
        if (writeUncertain) return;
        buttons.forEach(function (item) { item.disabled = true; });
        window.clearMiniAppError(status);
        try {
          var response = await write(field[0], !values[field[0]]);
          if (!response || !response.ok || !validMarks(response.data)) throw response || new Error('mark failed');
          applyMarks(response.data);
          buttons.forEach(function (item) { item.disabled = false; });
        } catch (error) {
          writeUncertain = mapWriteOutcomeUncertain(error);
          window.showMiniAppError(status, {
            title: 'Не удалось сохранить отметку.', operation: 'Изменение отметки группы',
            error: error, retry: writeUncertain && read ? reconcile : undefined
          });
          if (!writeUncertain) buttons.forEach(function (item) { item.disabled = false; });
        }
      });
      parent.appendChild(button);
      return button;
    });
    parent.appendChild(status);
    function validMarks(data) {
      return Boolean(data) && fields.every(function (item) { return typeof data[item[0]] === 'boolean'; });
    }
    function applyMarks(data) {
      fields.forEach(function (item, index) {
        values[item[0]] = data[item[0]];
        buttons[index].setAttribute('aria-pressed', String(values[item[0]]));
      });
    }
    async function reconcile() {
      var response = await read();
      if (!response || !response.ok || !validMarks(response.data)) throw response || new Error('mark state unavailable');
      applyMarks(response.data);
      writeUncertain = false;
      window.clearMiniAppError(status);
      buttons.forEach(function (item) { item.disabled = false; });
    }
  }

  function groupProfilePopup(point, marker) {
    state.groupProfileMarker = marker;
    marker.once('popupclose', function () {
      if (state.groupProfileMarker === marker) state.groupProfileMarker = null;
    });
    var card = document.createElement('div');
    card.className = 'group-profile-card';
    var avatar = participantAvatar({ first_name: point.first_name || point.title, photo: point.photo || point.icon });
    avatar.classList.add('group-profile-avatar');
    var name = document.createElement('strong');
    name.textContent = point.first_name || point.title || 'Участник';
    var status = document.createElement('p');
    status.setAttribute('role', 'status');
    status.textContent = 'Загрузка профиля…';
    card.append(avatar, name, status);

    function appendTelegramLink(parent, text, href) {
      if (!/^https:\/\/(?:t\.me|telegram\.me)\/[\w+/-]+(?:\?[^\s]*)?$/i.test(href || '')) {
        parent.textContent = text;
        return;
      }
      var link = document.createElement('a');
      link.textContent = text;
      link.href = href;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.addEventListener('click', function (event) {
        var webApp = window.Telegram && window.Telegram.WebApp;
        if (!webApp || typeof webApp.openTelegramLink !== 'function') return;
        try {
          webApp.openTelegramLink(link.href);
          event.preventDefault();
        } catch (error) {
          // The link remains available through browser navigation.
        }
      });
      parent.appendChild(link);
    }

    serviceAuthRequest('/api/group/map/', { params: Object.assign(
      {}, state.loadedGroupParams, { profile_uuid: point.uuid, defer_bot_link: '1' }
    ) }).then(function (response) {
      if (!response.ok || !response.data) throw new Error('profile unavailable');
      var profile = response.data;
      if (profile.first_name) name.textContent = profile.first_name;
      if (profile.photo && profile.photo !== (point.photo || point.icon)) {
        var photo = participantAvatar(profile);
        photo.classList.add('group-profile-avatar');
        avatar.replaceWith(photo);
      }
      function showBotProfile(href) {
        var botProfile = document.createElement('div');
        appendTelegramLink(botProfile, 'Профиль доверия в Telegram', href);
        card.insertBefore(botProfile, status);
        if (marker.isPopupOpen()) marker.getPopup().update();
      }
      if (profile.bot_profile_url) {
        showBotProfile(profile.bot_profile_url);
      } else if (profile.bot_profile_start) {
        if (!state.groupBotUsername) state.groupBotUsername = loadBotData().catch(function () { return null; });
        state.groupBotUsername.then(function (username) {
          if (username) showBotProfile('https://t.me/' + encodeURIComponent(username) + '?start=' + encodeURIComponent(profile.bot_profile_start));
          else state.groupBotUsername = null;
        });
      }
      if (profile.common_groups && profile.common_groups.length) {
        var label = document.createElement('strong');
        label.textContent = 'Общие группы';
        var list = document.createElement('ul');
        profile.common_groups.forEach(function (group) {
          var item = document.createElement('li');
          appendTelegramLink(item, group.title, group.url);
          list.appendChild(item);
        });
        card.append(label, list);
      }
      status.textContent = '';
      groupProfileTrustControls(card, status, profile, point.uuid, marker);
    if (state.auth && state.auth.auth_token && point.uuid && !point.is_self && !profile.is_self) {
      serviceAuthRequest('/api/group/evening/meetups/', { params: { target_uuid: point.uuid } }).then(function (marks) {
        if (!marks.ok || !marks.data) return;
        var controls = document.createElement('div');
        controls.className = 'meetup-person';
        card.insertBefore(controls, status);
        appendMeetupMarks(controls, marks.data, [['meet', 'Встретиться'], ['excluded', 'Исключить']], function (mark, value) {
          return serviceAuthRequest('/api/group/evening/meetups/', {
            method: 'POST', json: { action: 'person', target_uuid: point.uuid, mark: mark, value: value }
          });
        }, function () { return serviceAuthRequest('/api/group/evening/meetups/', { params: { target_uuid: point.uuid } }); });
        if (marker.isPopupOpen()) marker.getPopup().update();
      }).catch(function () {});
    }
      if (marker.isPopupOpen()) marker.getPopup().update();
    }).catch(function () {
      status.textContent = 'Не удалось загрузить профиль. Откройте карточку снова.';
      if (marker.isPopupOpen()) marker.getPopup().update();
    });
    return card;
  }

  function groupProfileTrustControls(card, status, profile, uuid, marker) {
    var controls = document.createElement('div');
    controls.className = 'group-profile-actions';
    var button = document.createElement('button');
    button.type = 'button';
    button.textContent = 'Доверять';
    var refreshScheduled = false;
    function updateButton(busy) {
      button.disabled = busy;
      button.setAttribute('aria-pressed', String(profile.attitude === 't'));
    }
    button.addEventListener('click', async function () {
      if (profile.attitude === 't') return;
      updateButton(true);
      status.textContent = 'Сохраняем…';
      try {
        var response = await serviceAuthRequest('/api/addoperation', { method: 'POST', json: {
          operation_type_id: 3, user_id_from: state.auth.user_uuid, user_id_to: uuid
        } });
        if (!response.ok && !(response.status === 400 && response.data && response.data.code === 'already')) {
          throw new Error('operation failed');
        }
        var current = response.data && response.data.currentstate;
        profile.attitude = current ? current.attitude : 't';
        status.textContent = 'Сохранено';
        if (!refreshScheduled && marker.isPopupOpen()) {
          refreshScheduled = true;
          marker.once('popupclose', function () { loadGroupPoints(false); });
        } else if (!marker.isPopupOpen()) {
          loadGroupPoints(false);
        }
      } catch (error) {
        status.textContent = 'Не удалось сохранить. Повторите попытку.';
      } finally {
        updateButton(false);
      }
    });
    controls.appendChild(button);
    updateButton(false);
    card.insertBefore(controls, status);
  }

  function clearParticipantMarkers(clearOffer) {
    state.serviceParticipantMarkers.forEach(function (marker) {
      if (state.map) state.map.removeLayer(marker);
    });
    state.serviceParticipantMarkers = [];
    state.serviceParticipantMarkersById = Object.create(null);
    if (clearOffer && state.serviceOfferMarker && state.map) state.map.removeLayer(state.serviceOfferMarker);
    if (clearOffer) state.serviceOfferMarker = null;
  }

  function renderParticipantRoster(roster) {
    clearParticipantMarkers(false);
    var offerCoords = serviceCoordinates(roster.offer);
    if (state.map && offerCoords) {
      if (state.serviceOfferMarker) state.map.removeLayer(state.serviceOfferMarker);
      state.serviceOfferMarker = window.L.marker(offerCoords, {
        icon: window.L.divIcon({ className: 'service-offer-point', iconSize: [24, 24], iconAnchor: [12, 12] }),
        title: roster.offer.title || 'Точка предложения'
      }).addTo(state.map);
      state.serviceOfferMarker.bindPopup(proposalPopup(roster.offer));
    } else if (state.serviceOfferMarker && state.map) {
      state.map.removeLayer(state.serviceOfferMarker);
      state.serviceOfferMarker = null;
    }
    var groups = {};
    (roster.participants || []).forEach(function (node) {
      var coords = serviceCoordinates(node.meeting_point);
      if (!coords) return;
      var key = coords[0] + ',' + coords[1];
      if (!groups[key]) groups[key] = { coords: coords, people: [] };
      groups[key].people.push(node);
    });
    Object.keys(groups).forEach(function (key) {
      if (!state.map) return;
      var group = groups[key];
      var first = group.people[0];
      var genderClass = first.gender === 'm' ? 'service-gender-m' :
        first.gender === 'f' ? 'service-gender-f' : 'service-gender-unknown';
      var isOwnMeeting = group.people.some(function (node) { return node.is_viewer; }) &&
        serviceCoordinates(state.serviceOwnPoint) && serviceCoordinates(state.serviceOwnPoint).join(',') === group.coords.join(',');
      var marker = window.L.marker(group.coords, {
        pane: isOwnMeeting ? ownPointPane() : 'markerPane',
        icon: participantMarkerIcon(first, genderClass, isOwnMeeting),
        title: group.people.map(function (node) { return node.first_name || 'Участник'; }).join(', ')
      }).addTo(state.map);
      marker.bindPopup(participantPopup(group.people));
      marker.serviceParticipants = group.people;
      marker.serviceCoords = group.coords;
      state.serviceParticipantMarkers.push(marker);
      group.people.forEach(function (node) {
        var id = participantId(node);
        if (id) state.serviceParticipantMarkersById[id] = marker;
      });
    });
    renderServiceOwnPoint();
  }

  function clearParticipantSearch(clearInput) {
    state.serviceSearchSelectedId = '';
    if (clearInput) el.serviceSearchInput.value = '';
    el.serviceSearchResults.textContent = '';
    setText(el.serviceSearchStatus, '');
    if (state.map && state.map.closePopup) state.map.closePopup();
    Object.keys(state.serviceParticipantMarkersById).forEach(function (id) {
      var marker = state.serviceParticipantMarkersById[id];
      if (marker && marker.serviceParticipants) marker.bindPopup(participantPopup(marker.serviceParticipants));
    });
  }

  function matchesGroupSearch(query, fields) {
    return !query || fields.some(function (field) {
      return typeof field === 'string' && field.toLocaleLowerCase().includes(query);
    });
  }

  function participantSearchFields(node) {
    return ['first_name', 'name', 'aliases', 'username'].reduce(function (fields, key) {
      var value = node && node[key];
      (Array.isArray(value) ? value : [value]).forEach(function (item) {
        if (typeof item === 'string') fields.push(item);
      });
      return fields;
    }, []);
  }

  function selectParticipantSearchResult(node) {
    clearParticipantSearch(false);
    var id = participantId(node);
    state.serviceSearchSelectedId = id;
    var marker = state.serviceParticipantMarkersById[id];
    if (!marker) {
      setText(el.serviceSearchStatus, (node.first_name || node.name || node.username || 'Участник') + ' — Нет точки на карте');
      renderParticipantSearchResults();
      return;
    }
    marker.bindPopup(participantPopup(marker.serviceParticipants, id));
    var coords = marker.serviceCoords;
    if (state.map && coords) state.map.panTo({ lat: coords[0], lng: coords[1] });
    marker.openPopup();
    setText(el.serviceSearchStatus, node.first_name || node.name || node.username || 'Участник');
    renderParticipantSearchResults();
  }

  function renderParticipantSearchResults() {
    el.serviceSearchResults.textContent = '';
    var query = String(el.serviceSearchInput.value || '').trim().toLocaleLowerCase();
    if (!query || !state.serviceParticipantRoster || state.serviceDenied) return;
    var unique = Object.create(null);
    var ordered = [];
    (state.serviceParticipantRoster.participants || []).forEach(function (node) {
      if (!serviceCoordinates(node.meeting_point)) return;
      var id = participantId(node);
      if (!id) return;
      if (!unique[id]) {
        unique[id] = { node: node, fields: [] };
        ordered.push(unique[id]);
      }
      unique[id].fields = unique[id].fields.concat(participantSearchFields(node));
    });
    var matches = ordered.filter(function (person) {
      return person.fields.some(function (field) { return field.toLocaleLowerCase().includes(query); });
    }).map(function (person) { return person.node; });
    if (!matches.length) {
      setText(el.serviceSearchStatus, 'Не найдено среди загруженных');
      return;
    }
    if (!state.serviceSearchSelectedId) setText(el.serviceSearchStatus, matches.length + ' найдено');
    matches.slice(0, 10).forEach(function (node) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'service-search-result';
      var id = participantId(node);
      var label = node.first_name || node.name || node.username || 'Участник';
      button.textContent = label + (state.serviceParticipantMarkersById[id] ? '' : ' — Нет точки на карте');
      button.setAttribute('aria-pressed', state.serviceSearchSelectedId === id ? 'true' : 'false');
      button.addEventListener('click', function () { selectParticipantSearchResult(node); });
      el.serviceSearchResults.appendChild(button);
    });
  }

  function setParticipantSearchOpen(open) {
    state.serviceSearchOpen = Boolean(open);
    el.serviceSearch.hidden = !state.serviceSearchOpen;
    setText(el.serviceSearchToggle, 'Поиск участников');
    el.serviceSearchToggle.setAttribute('aria-expanded', state.serviceSearchOpen ? 'true' : 'false');
    if (state.serviceSearchOpen) {
      if (el.serviceSearchInput.focus) el.serviceSearchInput.focus();
    } else {
      clearParticipantSearch(true);
      if (el.serviceSearchToggle.focus) el.serviceSearchToggle.focus();
    }
  }

  function participantCanWrite(roster) {
    return Boolean(roster && (!roster.viewer_is_executor || roster.viewer_has_point));
  }

  function updateParticipantControls(roster) {
    var writable = participantCanWrite(roster) && !state.serviceDenied;
    var canWrite = writable && Boolean(state.map && state.auth && state.auth.auth_token);
    el.serviceSetPoint.hidden = el.serviceSetPoint.disabled = !canWrite;
    setText(el.serviceSetPoint, roster.viewer_has_point ? 'Изменить место встречи' : 'Указать место встречи');
    if (roster.viewer_is_executor || roster.viewer_has_point || state.serviceDenied) {
      el.serviceParticipantNotice.hidden = true;
    }
    setText(el.serviceOwnPointInfo, roster.viewer_has_point ? 'Точка сохранена' : 'Ваша точка ещё не указана.');
    if (!roster.viewer_is_executor && !roster.viewer_has_point && !state.serviceNoticeShown) {
      state.serviceNoticeShown = true;
      el.serviceParticipantNotice.hidden = false;
    }
    if (!serviceCoordinates(roster.offer)) {
      setText(el.serviceSelectedInfo, 'У предложения не указано место на карте. Уточните место в предложении.');
    } else {
      setText(el.serviceSelectedInfo, roster.offer.title || 'Карта участников предложения');
    }
  }

  function clearParticipantData(message) {
    state.serviceRequestId += 1;
    state.serviceDenied = true;
    state.serviceParticipantRoster = null;
    if (state.mapPointPicker && state.mapPointPicker.options.booking) {
      state.mapPointPicker.busy = false;
      closeMapPointPicker(true);
    }
    clearParticipantSearch(true);
    if (state.map && state.map.closePopup) state.map.closePopup();
    clearParticipantMarkers(true);
    el.serviceParticipantNotice.hidden = true;
    el.serviceSetPoint.disabled = true;
    el.serviceSetPoint.hidden = true;
    setText(el.serviceSelectedInfo, '');
    setText(el.serviceOwnPointInfo, '');
    el.serviceGraphLink.hidden = true;
    if (message) setMapStatus(message);
  }

  async function loadServiceParticipants() {
    var requestId = ++state.serviceRequestId;
    var response = await serviceAuthRequest('/api/service/participants', {
      params: { offer_sid: state.serviceOfferSid }
    });
    if (requestId !== state.serviceRequestId) return null;
    if (response.status === 401 || response.status === 403) {
      clearParticipantData('Нет доступа к участникам этого предложения.');
      return null;
    }
    if (!response.ok || !response.data) {
      state.serviceParticipantRoster = null;
      clearParticipantSearch(true);
      el.serviceGraphLink.hidden = true;
      el.serviceSetPoint.hidden = true;
      el.serviceSetPoint.disabled = true;
      throw new Error(responseMessage(response, 'Не удалось загрузить участников предложения.'));
    }
    var hasParticipants = Array.isArray(response.data.participants) && response.data.participants.length > 0;
    clearParticipantSearch(!hasParticipants);
    state.serviceDenied = false;
    showParticipantRoster(response.data);
    if (hasParticipants) renderParticipantSearchResults();
    if (!state.serviceHasViewport && state.map && !state.mapPointPicker) {
      var offerCoords = serviceCoordinates(response.data.offer);
      var viewer = (response.data.participants || []).find(function (node) { return node.is_viewer; });
      var ownCoords = viewer && serviceCoordinates(viewer.meeting_point);
      if (offerCoords && ownCoords) {
        state.map.fitBounds([offerCoords, ownCoords], { padding: [36, 36], maxZoom: 14 });
        state.serviceHasViewport = true;
        updateServiceUrl();
      } else if (offerCoords) {
        state.map.setView(offerCoords, Math.max(12, state.map.getZoom()));
        state.serviceHasViewport = true;
        updateServiceUrl();
      }
    }
    return response.data;
  }

  function showParticipantRoster(roster) {
    state.serviceParticipantRoster = roster;
    if (state.serviceOfferSid && Array.isArray(roster.participants)) {
      el.serviceGraphLink.href = 'https://d3.doverabot.ru/?service_offer_sid=' + encodeURIComponent(state.serviceOfferSid);
      el.serviceGraphLink.hidden = false;
    } else {
      el.serviceGraphLink.hidden = true;
    }
    updateParticipantControls(roster);
    renderParticipantRoster(roster);
  }

  function initServiceViewport() {
    if (state.serviceViewportResizeBound) return;
    state.serviceViewportResizeBound = true;
    if (state.map && state.map.zoomControl && state.map.zoomControl.setPosition) {
      state.map.zoomControl.setPosition('bottomleft');
    }
    function resizeMap() {
      if (!el.map) return;
      var center = state.map && state.map.getCenter ? state.map.getCenter() : null;
      var zoom = state.map && state.map.getZoom ? state.map.getZoom() : null;
      var viewport = window.visualViewport;
      var viewportTop = viewport && Number.isFinite(viewport.offsetTop) ? viewport.offsetTop : 0;
      var viewportHeight = viewport && Number.isFinite(viewport.height) ? viewport.height : window.innerHeight;
      var parent = el.map.parentNode && el.map.parentNode.parentNode;
      var parentTop = parent && parent.getBoundingClientRect ? parent.getBoundingClientRect().top : 0;
      var height = viewportTop + viewportHeight - parentTop;
      if (height > 0) {
        if (parent && parent.style) { parent.style.height = height + 'px'; parent.style.minHeight = '0'; }
        el.map.style.height = '';
      }
      window.requestAnimationFrame(function () {
        if (!state.map || !state.map.invalidateSize) return;
        state.serviceViewportResizing = true;
        state.map.invalidateSize({ pan: false });
        var resizedCenter = state.map.getCenter();
        if (center && (center.lat !== resizedCenter.lat || center.lng !== resizedCenter.lng || zoom !== state.map.getZoom())) {
          state.map.setView(center, zoom, { animate: false });
        }
        state.serviceViewportResizing = false;
      });
    }
    state.mapViewportResize = resizeMap;
    window.addEventListener('resize', resizeMap);
    window.addEventListener('orientationchange', resizeMap);
    if (window.visualViewport && window.visualViewport.addEventListener) {
      window.visualViewport.addEventListener('resize', resizeMap);
      window.visualViewport.addEventListener('scroll', resizeMap);
    }
    var telegram = window.Telegram && window.Telegram.WebApp;
    if (telegram && telegram.onEvent) telegram.onEvent('viewportChanged', resizeMap);
    if (window.ResizeObserver) new window.ResizeObserver(resizeMap).observe(el.filterForm);
    resizeMap();
  }

  async function initServiceParticipantsMode() {
    state.serviceMode = true;
    state.serviceParticipantsMode = true;
    document.body.classList.add('service-mode');
    document.body.classList.add('service-participants-mode');
    $('pageTitle').textContent = 'Участники предложения';
    el.serviceControls.hidden = true;
    setText(el.serviceControlsToggle, 'Точка встречи/отправления');
    $('serviceOfferAccordion').hidden = false;
    el.serviceSearch.hidden = true;
    setText($('serviceParticipantNoticeText'), 'Чтобы увидеть точки участников, укажите место встречи или отправления. Его увидят исполнитель и подтверждённые участники предложения.');
    el.serviceSearchToggle.hidden = false;
    setText(el.serviceSearchToggle, 'Поиск участников');
    el.serviceSearchToggle.setAttribute('aria-label', 'Поиск участников');
    el.serviceSearchToggle.setAttribute('aria-expanded', 'false');
    el.serviceSetPoint.hidden = true;
    el.serviceCandidatePin.hidden = true;
    el.serviceParticipantNotice.hidden = true;
    state.serviceOfferSid = new URLSearchParams(window.location.search).get('offer_sid') || '';
    state.auth = await window.check_auth(false);
    state.map = window.L ? window.L.map(el.map, { zoomControl: true, scrollWheelZoom: true,
      doubleClickZoom: true }).setView(MOSCOW, 10) : null;
    if (state.map && state.map.attributionControl) state.map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
    initServiceViewport();
    if (!state.map) {
      el.map.className = 'fallback-map';
      setMapError('Карта недоступна. Точки нельзя показать или изменить.');
      return;
    }
    window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '&copy; OpenStreetMap'
    }).addTo(state.map);
    await loadServiceProfile();
    var params = new URLSearchParams(window.location.search);
    var savedLat = Number(params.get('service_lat'));
    var savedLng = Number(params.get('service_lng'));
    var savedZoom = Number(params.get('service_zoom'));
    if (params.has('service_lat') && params.has('service_lng') && Number.isFinite(savedLat) &&
        Number.isFinite(savedLng) && savedLat >= -90 && savedLat <= 90 && savedLng >= -180 && savedLng <= 180) {
      state.map.setView([savedLat, savedLng], Number.isFinite(savedZoom) ? savedZoom : 10);
      state.serviceHasViewport = true;
    }
    el.serviceSetPoint.addEventListener('click', function () {
      var roster = state.serviceParticipantRoster;
      if (state.serviceDenied || !participantCanWrite(roster) || !state.auth || !state.auth.auth_token) return;
      var viewer = (roster.participants || []).find(function (node) { return node.is_viewer; });
      openMapPointPicker({
        booking: true,
        coords: viewer && serviceCoordinates(viewer.meeting_point), remove: Boolean(roster.viewer_has_point),
        info: 'Точку увидят исполнитель и подтверждённые участники предложения.',
        write: async function (remove, point) {
          var current;
          try {
            current = await loadServiceParticipants();
          } catch (error) {
            if (!state.serviceDenied && !state.serviceParticipantRoster) showParticipantRoster(roster);
            throw error;
          }
          if (!current || !participantCanWrite(current) || state.serviceDenied) throw new Error('access denied');
          if (remove && !current.viewer_has_point) return;
          var viewer = (current.participants || []).find(function (node) { return node.is_viewer; });
          var saved = viewer && viewer.meeting_point;
          if (!remove && saved && Number(saved.latitude) === Number(point.latitude) && Number(saved.longitude) === Number(point.longitude)) return;
          var response = await serviceAuthRequest('/api/service/participant-point', {
            method: remove ? 'DELETE' : 'PUT', json: remove ? { offer_sid: state.serviceOfferSid } : Object.assign({ offer_sid: state.serviceOfferSid }, point)
          });
          if (state.serviceDenied) return;
          if (response.status === 401 || response.status === 403) {
            clearParticipantData('Нет доступа к участникам этого предложения.');
            return;
          }
          if (!response.ok) throw response;
          state.serviceRequestId += 1;
          (current.participants || []).forEach(function (node) {
            if (remove && (node.is_viewer || !current.viewer_is_executor)) delete node.meeting_point;
            if (!remove && node.is_viewer) node.meeting_point = point;
          });
          current.viewer_has_point = !remove;
          state.serviceHasViewport = true;
          roster = current;
          showParticipantRoster(current);
        },
        refresh: async function (remove) {
          try {
            await loadServiceParticipants();
          } catch (error) {
            if (state.serviceDenied) return;
            showParticipantRoster(roster);
            setMapError(remove ? 'Точка удалена, но не удалось обновить участников.' :
              'Точка сохранена, но не удалось обновить участников.');
          }
        }
      });
    });
    el.serviceNoticeClose.addEventListener('click', function () {
      state.serviceNoticeShown = true;
      el.serviceParticipantNotice.hidden = true;
    });
    el.serviceSearchInput.addEventListener('input', function () {
      if (!el.serviceSearchInput.value.trim()) {
        clearParticipantSearch(false);
        return;
      }
      clearParticipantSearch(false);
      renderParticipantSearchResults();
    });
    el.serviceSearchClear.addEventListener('click', function () { clearParticipantSearch(true); });
    el.serviceSearchToggle.addEventListener('click', function () {
      setParticipantSearchOpen(!state.serviceSearchOpen);
    });
    el.serviceSearch.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') setParticipantSearchOpen(false);
    });
    state.map.on('moveend', function () { updateServiceUrl(); });
    window.addEventListener('focus', function () {
      return loadServiceParticipants().catch(function (error) { setMapError('Не удалось загрузить участников предложения.', error); });
    });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') {
        return loadServiceParticipants().catch(function (error) { setMapError('Не удалось загрузить участников предложения.', error); });
      }
    });
    try {
      await loadServiceParticipants();
    } catch (error) {
      setMapError('Не удалось загрузить участников предложения.', error);
    }
  }

  async function requestServiceOffers() {
    var requestId = ++state.serviceLoadId;
    var page = 0;
    var offers = [];
    var selected = null;
    var selectedUnavailable = false;
    do {
      var params = Object.assign(serviceBoundsParams(), { page: page });
      if (page === 0 && state.serviceOfferSid && !selectedUnavailable) params.offer_sid = state.serviceOfferSid;
      var response = await serviceAuthRequest('/api/service/map', { params: params });
      if (page === 0 && response.status === 404 && state.serviceOfferSid) {
        selectedUnavailable = true;
        setServiceSelectedInfo(null);
        delete params.offer_sid;
        response = await serviceAuthRequest('/api/service/map', { params: params });
      }
      if (response.status === 401 || response.status === 403) {
        state.serviceWriteDenied = true;
        el.serviceSetPoint.hidden = true;
        el.serviceSetPoint.disabled = true;
        if (state.mapPointPicker && !state.mapPointPicker.busy) closeMapPointPicker(true);
        state.serviceOffers = [];
        state.serviceSelectedOffer = null;
        state.serviceMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
        state.serviceMarkers = [];
        setText(el.serviceSelectedInfo, '');
        throw new Error(responseMessage(response, 'Нет доступа к карте предложений.'));
      }
      if (!response.ok || !response.data) throw new Error(responseMessage(response, 'Не удалось загрузить карту предложений.'));
      if (page === 0) selected = response.data.selected_offer || null;
      offers = offers.concat(response.data.offers || []);
      page = response.data.next_page;
    } while (page !== null && page !== undefined);
    if (requestId !== state.serviceLoadId) return null;
    state.serviceOffers = offers;
    state.serviceSelectedOffer = selected;
    setServiceSelectedInfo(selected);
    renderServiceMarkers(offers);
    return selected;
  }

  function groupMapParams() {
    return Object.assign({
      chat_id: state.groupChatId, chat_instance: state.groupChatInstance, scope: state.groupScope
    }, state.groupSourceParams);
  }
  function clusterView(coords, padding) {
    var map = state.map;
    var zoom = map.getZoom();
    if (coords.some(function (point) { return point[0] !== coords[0][0] || point[1] !== coords[0][1]; })) {
      var bounds = window.L.latLngBounds(coords);
      zoom = Math.max(zoom, map.getBoundsZoom(bounds, false, [2 * padding, 2 * padding]));
    }
    var first = map.project(coords[0], zoom);
    var left = first.x, right = first.x, top = first.y, bottom = first.y;
    coords.forEach(function (point) {
      var pixel = map.project(point, zoom);
      left = Math.min(left, pixel.x);
      right = Math.max(right, pixel.x);
      top = Math.min(top, pixel.y);
      bottom = Math.max(bottom, pixel.y);
    });
    var center = map.unproject({ x: (left + right) / 2, y: (top + bottom) / 2 }, zoom);
    return { center: [center.lat, center.lng], zoom: zoom };
  }

  async function loadGroupPoints(fit) {
    if (!state.auth || !state.auth.auth_token || !state.auth.user_uuid || !state.serviceOwnPoint) return false;
    if (state.groupScope === 'source' && !state.groupChatId && !state.groupChatInstance) return false;
    if (el.groupMapFilters) el.groupMapFilters.hidden = Boolean(state.groupEveningVisible);
    var requestId = state.groupRequestId = (state.groupRequestId || 0) + 1;
    var controller = new AbortController();
    var timer;
    var active = true;
    setMapStatus('');
    el.groupPointsRetry.hidden = true;
    el.groupLoadProgress.hidden = false;
    el.groupLoadProgress.textContent = 'Загрузка карты: ожидание данных…';
    try {
      var groupParams = groupMapParams();
      var authenticated = state.auth && state.auth.auth_token && state.auth.user_uuid;
      var response = await Promise.race([serviceAuthRequest(authenticated ? '/api/group/map/' : '/api/user/points/', {
        params: groupParams,
        signal: controller.signal,
        onProgress: function (progress) {
          if (!active || requestId !== state.groupRequestId || state.groupEveningVisible) return;
          el.groupLoadProgress.textContent = 'Загрузка карты: получено ' + progress.received +
            (progress.total ? ' из ' + progress.total : '') + ' байт';
        }
      }), new Promise(function (_, reject) { timer = window.setTimeout(function () { controller.abort(); reject(new Error('timeout')); }, 30000); })]);
      if (requestId !== state.groupRequestId) return false;
      var authRejected = response.status === 401;
      if (authRejected || (response.status === 403 && JSON.stringify(state.loadedGroupParams) === JSON.stringify(groupParams))) {
        clearMarkers();
        state.groupSphereData = state.groupData = { nodes: [], links: [] };
        if (el.groupFilterCounts) el.groupFilterCounts();
        $('groupFit').hidden = true;
        if (state.groupSphereReady && !state.groupSphereOffer) {
          el.groupSphereFrame.contentWindow.postMessage({ type: 'group-graph-data', data: state.groupSphereData }, window.location.origin);
        }
        watchGroupPoints([]);
      }
      if (authRejected) {
        state.auth = state.serviceOwnProfile = state.serviceOwnPoint = null;
        state.loadedGroupParams = null;
        state.serviceWriteDenied = true;
        if (state.serviceOwnMarker && state.map) state.map.removeLayer(state.serviceOwnMarker);
        state.serviceOwnMarker = null;
        el.mapMenuButton.hidden = el.profilePointMenu.hidden = true;
        if (el.groupMapFilters) el.groupMapFilters.hidden = true;
        el.groupSphere.hidden = true;
        setMapError(GROUP_MAP_AUTH_EXPIRED);
        return false;
      }
      if (!response.ok || !response.data || !Array.isArray(authenticated ? response.data.nodes : response.data.points)) throw new Error('load failed');
      var points = (authenticated ? response.data.nodes : response.data.points).filter(serviceCoordinates);
      if (authenticated) {
        if (el.groupOptions) el.groupOptions(response.data.groups || [], response.data.launch_group_chat_id);
        var pointIds = new Set(points.map(function (point) { return String(point.id); }));
        state.groupSphereData = Object.assign({}, response.data, { links: response.data.links || [] });
        state.groupData = Object.assign({}, response.data, { nodes: points, links: (response.data.links || []).filter(function (link) {
          return pointIds.has(String(link.source)) && pointIds.has(String(link.target));
        }) });
        if (state.groupSphereReady && !state.groupSphereOffer) el.groupSphereFrame.contentWindow.postMessage({ type: 'group-graph-data', data: state.groupSphereData }, window.location.origin);
      }
      clearMarkers();
      // The complement of the largest longitude gap is the shortest arc containing all points.
      var longitudes = points.map(function (point) { return serviceCoordinates(point)[1]; }).sort(function (a, b) { return a - b; });
      var start = longitudes[0], largestGap = longitudes.length ? longitudes[0] + 360 - longitudes[longitudes.length - 1] : 0;
      for (var i = 1; i < longitudes.length; i++) {
        if (longitudes[i] - longitudes[i - 1] > largestGap) {
          largestGap = longitudes[i] - longitudes[i - 1];
          start = longitudes[i];
        }
      }
      var center = state.map && state.map.getCenter && state.map.getCenter();
      var worldOffset = center && Number.isFinite(center.lng) ? 360 * Math.round((center.lng - start - (360 - largestGap) / 2) / 360) : 0;
      function groupCoordinates(point) {
        var coords = serviceCoordinates(point);
        if (coords && coords[1] < start) coords[1] += 360;
        if (coords) coords[1] += worldOffset;
        return coords;
      }
      var viewerUuid = state.auth && state.auth.user_uuid;
      function matchesPerson(point) {
        return (!viewerUuid || point.uuid !== viewerUuid) &&
          matchesGroupSearch(state.groupQuery, participantSearchFields(point).concat(point.title));
      }
      state.groupSearchPoints = function () { return points.filter(matchesPerson).map(groupCoordinates); };
      var bounds = points.map(groupCoordinates);
      function clusterGroupPoints() {
        var groups = [], anchors = new Map(), assigned = new Map();
        var size = 48;
        points.forEach(function (point, index) {
          if (!matchesPerson(point)) return;
          var coords = groupCoordinates(point);
          if (!coords) return;
          var key = coords.join(',');
          var group = assigned.get(key);
          if (!group) {
            var pixel = state.map.project(coords);
            var x = Math.round(pixel.x), y = Math.round(pixel.y);
            var column = Math.floor(x / size), row = Math.floor(y / size);
            // Each cell holds at most one visible anchor. Only its neighbours can collide.
            for (var c = column - 1; c <= column + 1 && !group; c++) {
              for (var r = row - 1; r <= row + 1 && !group; r++) {
                var anchor = anchors.get(c + ',' + r);
                if (anchor && Math.abs(anchor.x - x) < size && Math.abs(anchor.y - y) < size) group = anchor;
              }
            }
            if (!group) {
              group = { coords: coords, x: x, y: y, index: index, points: [], indexes: [] };
              anchors.set(column + ',' + row, group);
              groups.push(group);
            }
            assigned.set(key, group);
          }
          group.points.push(point);
          group.indexes.push(index);
        });
        return groups;
      }
      function renderGroupMarker(group) {
        var coords = group.coords;
        var point = group.points[0];
        var name = point.title || point.first_name || 'Участник';
        var count = group.points.length;
        var icon;
        if (count > 1) {
          var avatars = document.createElement('div');
          avatars.className = 'group-overlap-avatars group-overlap-avatars-' + Math.min(count, 4);
          avatars.setAttribute('aria-hidden', 'true');
          group.points.slice(0, count > 4 ? 3 : 4).forEach(function (member) {
            avatars.appendChild(participantAvatar({
              first_name: member.title || member.first_name || 'Участник',
              photo: member.photo || member.icon
            }));
          });
          if (count > 4) {
            var more = document.createElement('span');
            more.className = 'group-overlap-more';
            more.textContent = '+' + (count - 3);
            avatars.appendChild(more);
          }
          icon = window.L.divIcon({
            className: 'service-participant-point group-overlap-point',
            html: avatars, iconSize: [48, 48], iconAnchor: [24, 24]
          });
        } else icon = participantMarkerIcon({ first_name: name, photo: point.photo || point.icon }, '', false);
        var marker = window.L.marker(coords, {
          title: count > 1 ? 'Участники рядом: ' + count : name,
          icon: icon
        });
        if (!state.groupEveningVisible) marker.addTo(state.map);
        if (count > 1) {
          marker.on('click', function () {
            var view = clusterView(group.points.map(groupCoordinates), 72);
            expandedGroup = { zoom: view.zoom, points: new Set(group.points), pages: new Map() };
            state.map.setView(view.center, view.zoom, { animate: false });
            renderGroupMarkers();
          });
        } else if (point.uuid) {
          var markingMeeting = false;
          var meetingMarkUncertain = false;
          marker.on('dblclick', async function (event) {
            if (event.originalEvent) window.L.DomEvent.stopPropagation(event.originalEvent);
            if (markingMeeting || meetingMarkUncertain || !state.auth || !state.auth.auth_token) return;
            markingMeeting = true;
            try {
              var response = await serviceAuthRequest('/api/group/evening/meetups/', {
                method: 'POST', json: { action: 'person', target_uuid: point.uuid, mark: 'meet', value: true }
              });
              if (!response.ok) throw response;
            } catch (error) {
              meetingMarkUncertain = mapWriteOutcomeUncertain(error);
              setMapError('Не удалось сохранить отметку.', error, meetingMarkUncertain ? async function () { var marks = await serviceAuthRequest('/api/group/evening/meetups/', { params: { target_uuid: point.uuid } }); if (!marks.ok || typeof (marks.data && marks.data.meet) !== 'boolean') return; meetingMarkUncertain = marks.data.meet; setMapStatus(''); } : undefined);
            } finally { markingMeeting = false; }
          });
          marker.bindPopup(document.createElement('div'));
          marker.on('popupopen', function () { marker.setPopupContent(groupProfilePopup(point, marker)); });
        } else if (point.popup) marker.bindPopup(point.popup);
        state.markers[group.index] = marker;
      }
      var renderedGroups = new Map();
      var expandedGroup;
      function renderGroupPager(group, page, pages) {
        var control = document.createElement('div');
        control.className = 'group-fan-pager';
        window.L.DomEvent.disableClickPropagation(control);
        window.L.DomEvent.on(control, 'keydown', window.L.DomEvent.stopPropagation);
        [-1, 0, 1].forEach(function (step) {
          var child = document.createElement(step ? 'button' : 'span');
          if (step) {
            child.type = 'button';
            child.className = 'button secondary';
            child.textContent = step < 0 ? '‹' : '›';
            child.setAttribute('aria-label', step < 0 ? 'Предыдущие участники' : 'Следующие участники');
            child.setAttribute('aria-disabled', String(page + step < 0 || page + step >= pages));
            child.onclick = function () {
              if (page + step < 0 || page + step >= pages) return;
              expandedGroup.pages.set(group.index, page + step);
              renderGroupMarkers();
              var pager = state.markers['pager-' + group.index].getElement();
              if (pager) pager.querySelectorAll('button')[step < 0 ? 0 : 1].focus({ preventScroll: true });
            };
          } else {
            child.textContent = (page + 1) + '/' + pages;
            child.setAttribute('aria-label', 'Страница ' + (page + 1) + ' из ' + pages);
          }
          control.appendChild(child);
        });
        var marker = window.L.marker(group.coords, {
          keyboard: false,
          zIndexOffset: 1000,
          icon: window.L.divIcon({ className: 'group-fan-pager-icon', html: control, iconSize: [144, 48], iconAnchor: [72, 24] })
        });
        if (!state.groupEveningVisible) marker.addTo(state.map);
        return marker;
      }
      function renderGroupMarkers(resetExpansion) {
        if (expandedGroup && (resetExpansion || state.map.getZoom() < expandedGroup.zoom)) expandedGroup = undefined;
        var groups = new Map();
        clusterGroupPoints().forEach(function (group) {
          if (!expandedGroup || group.points.length < 2 || !group.points.some(function (point) {
            return expandedGroup.points.has(point);
          })) {
            groups.set(group.index, group);
            return;
          }
          var center = state.map.project(group.coords);
          var size = state.map.getSize();
          var maxRadius = Math.max(48, Math.min(size.x, size.y) / 2 - 48);
          var spacing = 24 * Math.SQRT2;
          var capacity = Math.floor(Math.PI / Math.asin(spacing / maxRadius));
          var radius = Math.max(48, spacing / Math.sin(Math.PI / group.points.length));
          var slots = [];
          if (group.points.length > capacity) {
            radius = maxRadius;
            for (var slot = 0; slot < capacity; slot++) {
              var direction = 2 * Math.PI * slot / capacity - Math.PI / 2;
              var x = radius * Math.cos(direction), y = radius * Math.sin(direction);
              if (Math.abs(x) >= 96 || Math.abs(y) >= 48) slots.push([x, y]);
            }
            capacity = slots.length;
          }
          var pages = Math.ceil(group.points.length / capacity);
          var page = Math.min(expandedGroup.pages.get(group.index) || 0, pages - 1);
          var start = page * capacity;
          var members = group.points.slice(start, start + capacity);
          if (pages > 1) groups.set('pager-' + group.index, {
            coords: group.coords, points: [], page: page, pages: pages, owner: group
          });
          members.forEach(function (point, member) {
            var angle = 2 * Math.PI * member / members.length - Math.PI / 2;
            var offset = slots[member] || [radius * Math.cos(angle), radius * Math.sin(angle)];
            var displayed = state.map.unproject({ x: center.x + offset[0], y: center.y + offset[1] });
            var index = group.indexes[start + member];
            groups.set(index, { coords: [displayed.lat, displayed.lng], index: index, points: [point] });
          });
        });
        if (state.serviceOwnMarker) {
          var spots = Array.from(groups.values(), function (group) {
            return { group: group, pixel: state.map.project(group.coords), halfWidth: group.owner ? 72 : 24 };
          });
          separateOwnMarker(state.map, state.serviceOwnMarker, spots, function (spot, coords) {
            var group = spot.group;
            groups.set(group.owner ? 'pager-' + group.owner.index : group.index,
              Object.assign({}, group, { coords: coords }));
          });
        }
        renderedGroups.forEach(function (previous, index) {
          var group = groups.get(index);
          if (group && group.coords[0] === previous.coords[0] && group.coords[1] === previous.coords[1] &&
              group.page === previous.page && group.pages === previous.pages &&
              group.points.length === previous.points.length && group.points.every(function (point, member) {
                return point === previous.points[member];
              })) {
            groups.set(index, previous);
            return;
          }
          state.map.removeLayer(state.markers[index]);
          delete state.markers[index];
        });
        groups.forEach(function (group, index) {
          if (renderedGroups.get(index) === group) return;
          if (group.owner) state.markers[index] = renderGroupPager(Object.assign({}, group.owner, { coords: group.coords }), group.page, group.pages);
          else renderGroupMarker(group);
        });
        renderedGroups = groups;
        if (state.renderGroupTrustLinks) state.renderGroupTrustLinks();
      }
      if (authenticated && state.map) {
        var viewer = points.find(function (point) { return viewerUuid && point.uuid === viewerUuid; });
        state.renderGroupTrustLinks = function () {
          var byId = new Map();
          var locations = [];
          renderedGroups.forEach(function (group) {
            group.points.forEach(function (point) { byId.set(String(point.id), locations.length); });
            locations.push(group.coords);
          });
          if (viewer && state.serviceOwnMarker) {
            var own = state.serviceOwnMarker.getLatLng();
            byId.set(String(viewer.id), locations.length);
            locations.push([own.lat, own.lng]);
          }
          var groups = new Map(), directions = new Set(), largestCount = 2;
          state.groupData.links.forEach(function (link, index) {
            var source = byId.get(String(link.source)), target = byId.get(String(link.target));
            if (source === undefined || target === undefined || source === target || !['t', 'mt'].includes(link.attitude)) return;
            var direction = source + ':' + target, key = direction + ':' + link.attitude;
            if (!groups.has(key)) groups.set(key, { index: index, source: source, target: target, count: 0 });
            directions.add(direction);
            largestCount = Math.max(largestCount, ++groups.get(key).count);
          });
          var representatives = new Map();
          groups.forEach(function (group) { representatives.set(group.index, group); });
          state.groupData.links.forEach(function (link, index) {
            var group = representatives.get(index);
            var line = state.markers['link-' + index], arrow = state.markers['arrow-' + index];
            if (!group) {
              if (line) {
                state.map.removeLayer(line);
                state.map.removeLayer(arrow);
                delete state.markers['link-' + index];
                delete state.markers['arrow-' + index];
              }
              return;
            }
            var from = locations[group.source], to = locations[group.target];
            var weight = 3 + 5 * Math.log(group.count) / Math.log(largestCount);
            var mixed = groups.has(group.source + ':' + group.target + ':' + (link.attitude === 't' ? 'mt' : 't'));
            var reciprocal = directions.has(group.target + ':' + group.source);
            var extraBend = mixed && link.attitude === 'mt' ? 32 : 0;
            var start = state.map.project(from), end = state.map.project(to);
            var dx = end.x - start.x, dy = end.y - start.y, distance = Math.hypot(dx, dy);
            var path = [start, end], arrowPoint = { x: start.x + dx * 0.65, y: start.y + dy * 0.65 };
            var tangentX = dx, tangentY = dy, control1, control2, arrowStep = 13;
            // Bend short links outside the avatars and put reciprocal arrows on opposite sides.
            if (distance >= 1 && (distance < 100 || mixed || reciprocal)) {
              var bend = (distance < 100 ? 68 : 16) + extraBend;
              var offsetX = -dy / distance * bend * 4 / 3, offsetY = dx / distance * bend * 4 / 3;
              var along = 1 / 3 - (distance < 100 ? 20 / distance : 0);
              control1 = { x: start.x + dx * along + offsetX, y: start.y + dy * along + offsetY };
              control2 = { x: end.x - dx * along + offsetX, y: end.y - dy * along + offsetY };
            } else if (distance < 1) {
              var side = group.source < group.target ? -1 : 1;
              control1 = { x: start.x + side * (64 + extraBend), y: start.y - 48 };
              control2 = { x: end.x + side * (64 + extraBend), y: end.y + 48 };
              arrowStep = 10;
            }
            if (control1) {
              var segments = 20;
              path = Array.from({ length: segments + 1 }, function (_, step) {
                var t = step / segments, u = 1 - t;
                var point = {
                  x: u ** 3 * start.x + 3 * u * u * t * control1.x + 3 * u * t * t * control2.x + t ** 3 * end.x,
                  y: u ** 3 * start.y + 3 * u * u * t * control1.y + 3 * u * t * t * control2.y + t ** 3 * end.y
                };
                if (step === arrowStep) {
                  arrowPoint = point;
                  tangentX = u * u * (control1.x - start.x) + 2 * u * t * (control2.x - control1.x) + t * t * (end.x - control2.x);
                  tangentY = u * u * (control1.y - start.y) + 2 * u * t * (control2.y - control1.y) + t * t * (end.y - control2.y);
                }
                return point;
              });
            }
            var coords = path.map(function (point) { return state.map.unproject(point); });
            var arrowCoords = state.map.unproject(arrowPoint);
            var angle = Math.atan2(tangentX, -tangentY) * 180 / Math.PI;
            var icon = window.L.divIcon({
              className: link.attitude === 'mt' ? 'group-trust-arrow group-mistrust-arrow' : 'group-trust-arrow', html: '<span style="transform:rotate(' + angle + 'deg)">▲</span>',
              iconSize: [24, 24], iconAnchor: [12, 12]
            });
            if (line) {
              line.setStyle({ weight: weight });
              line.setLatLngs(coords);
              arrow.setLatLng(arrowCoords).setIcon(icon);
            } else {
              state.markers['link-' + index] = window.L.polyline(coords, { className:'group-trust-line', color: link.attitude === 'mt' ? '#a32828' : '#176b4b', dashArray: link.attitude === 'mt' ? '5 5' : undefined, weight: weight, opacity: 0.85, interactive: false, smoothFactor: 0 });
              state.markers['arrow-' + index] = window.L.marker(arrowCoords, {
                interactive: false, keyboard: false, zIndexOffset: 1000, icon: icon
              });
              if (!state.groupEveningVisible) {
                state.markers['link-' + index].addTo(state.map);
                state.markers['arrow-' + index].addTo(state.map);
              }
            }
          });
          if (state.updateDatingTrustLinks) state.updateDatingTrustLinks();
        };
      }
      if (state.groupEveningVisible) Object.keys(state.markers).forEach(function (key) { state.map.removeLayer(state.markers[key]); });
      renderServiceOwnPoint();
      var groupFit = $('groupFit');
      state.groupFitAvailable = withServiceOwnPoint(bounds).length > 0;
      if (!state.groupEveningVisible && !document.body.classList.contains('dating-map-active')) groupFit.hidden = !state.groupFitAvailable;
      state.fitGroupMap = function () {
        if (!state.groupEveningVisible) fitMapPoints(withServiceOwnPoint(bounds));
      };
      if (fit && !state.groupMapInteracted && !state.mapPointPicker && !state.groupEveningVisible &&
          !document.body.classList.contains('dating-map-active') && bounds.length) {
        if (bounds.some(function (coords) { return coords[0] !== bounds[0][0] || coords[1] !== bounds[0][1]; })) {
          var padding = 36;
          var fitZoom = state.map.getBoundsZoom(bounds, false, [padding * 2, padding * 2]);
          state.map.fitBounds(bounds, { padding: [padding, padding], maxZoom: fitZoom - 1, animate: false });
        } else {
          state.map.setView(bounds[0], 11, { animate: false });
        }
      }
      if (state.map) {
        state.renderGroupMarkers = renderGroupMarkers;
        renderGroupMarkers();
      }
      state.loadedGroupParams = groupParams;
      if (el.groupFilterCounts) el.groupFilterCounts(points.length, response.data.option_counts);
      if (!state.groupEveningVisible) setMapStatus(points.length ? '' : 'В группе пока нет точек на карте.');
      watchGroupPoints(response.data.chat_ids || (state.groupChatId ? [state.groupChatId] : []));
      return true;
    } catch (error) {
      if (requestId === state.groupRequestId && !state.groupEveningVisible) {
        setMapError('Не удалось обновить точки группы.', error, function () { return loadGroupPoints(true); });
      }
      return false;
    } finally {
      active = false;
      window.clearTimeout(timer);
      if (requestId === state.groupRequestId) el.groupLoadProgress.hidden = true;
    }
  }

  function watchGroupPoints(chatIds) {
    var scope = state.groupScope;
    var key = scope + ':' + chatIds.slice().sort().join(',');
    if (state.groupWatchKey === key) return;
    if (state.stopGroupWatch) state.stopGroupWatch();
    state.groupWatchKey = key;
    if (!chatIds.length || typeof window.WebSocket !== 'function') return;
    var url = apiUrl('/api/group/map/live/');
    if (url.protocol !== 'https:') return;
    url.protocol = 'wss:';

    var stopped = false, loading = false, pending = false;
    async function refresh() {
      if (stopped || scope !== state.groupScope) return;
      if (state.groupProfileMarker && state.groupProfileMarker.isPopupOpen()) {
        if (!pending) state.groupProfileMarker.once('popupclose', refresh);
        pending = true;
        return;
      }
      pending = true;
      if (loading) return;
      loading = true;
      while (pending && !stopped && scope === state.groupScope) {
        pending = false;
        await loadGroupPoints(false);
      }
      loading = false;
    }

    function subscribe(ids) {
      var socket, timer, subscribed = false, delay = 1000;
      function connect() {
        if (stopped || scope !== state.groupScope) return;
        socket = new window.WebSocket(url.href);
        socket.onopen = function () {
          socket.send(JSON.stringify({ token: state.auth.auth_token, chat_ids: ids }));
        };
        socket.onmessage = function (event) {
          var message = JSON.parse(event.data);
          if (message.type === 'subscribed') {
            subscribed = message.chat_ids.length > 0;
            delay = 1000;
            refresh();
          } else if (message.type === 'points_changed' && subscribed) {
            refresh();
          }
        };
        socket.onclose = function () {
          subscribed = false;
          if (stopped) return;
          timer = window.setTimeout(connect, delay * (1 + Math.random() / 4));
          delay = Math.min(delay * 2, 30000);
        };
      }
      function close() {
        subscribed = false;
        window.clearTimeout(timer);
        if (socket) {
          socket.onopen = socket.onmessage = socket.onclose = null;
          socket.close();
        }
      }
      return { connect: connect, close: close };
    }

    var subscriptions = [];
    // The server accepts at most 32 chat IDs per socket.
    for (var offset = 0; offset < chatIds.length; offset += 32) {
      subscriptions.push(subscribe(chatIds.slice(offset, offset + 32)));
    }
    function connectAll() {
      subscriptions.forEach(function (subscription) { subscription.connect(); });
    }
    function suspend() {
      stopped = true;
      subscriptions.forEach(function (subscription) { subscription.close(); });
    }
    function resume(event) {
      if (event.persisted) {
        stopped = false;
        connectAll();
      }
    }
    window.addEventListener('pagehide', suspend);
    window.addEventListener('pageshow', resume);
    state.stopGroupWatch = function () {
      suspend();
      window.removeEventListener('pagehide', suspend);
      window.removeEventListener('pageshow', resume);
    };
    connectAll();
  }

  async function initGroupMode(chatId, groupCard = false, datingStartParam) {
    var personalEntry = !groupCard && !chatId;
    var entryParams = new URLSearchParams(window.location.search);
    var sharedEveningEvent = entryParams.get('evening_event');
    var sharedEveningToken = entryParams.get('share_token');
    state.groupMapMode = true;
    state.groupChatId = chatId;
    state.groupScope = personalEntry ? 'personal' : 'source';
    state.serviceMode = true;
    document.body.classList.add('service-mode', 'group-map-mode');
    $('pageTitle').textContent = 'Карта участников';
    el.mapMenuButton.setAttribute('aria-controls', 'profilePointMenu');
    initMap();
    initServiceViewport();
    ['pointerdown', 'wheel', 'keydown'].forEach(function (event) {
      el.map.addEventListener(event, function () { state.groupMapInteracted = true; }, { once: true });
    });
    setMapStatus('');
    el.groupLoadProgress.hidden = false;
    el.groupLoadProgress.textContent = 'Авторизация в Telegram…';
    var authTimer, authTimedOut = false;
    var authPromise = Promise.race([window.check_auth(false, !datingStartParam), new Promise(function (_, reject) { authTimer = window.setTimeout(function () { authTimedOut = true; reject(new Error('timeout')); }, 30000); })]);
    el.mapMenuButton.hidden = true;
    el.profilePointControl.hidden = false;
    el.profilePointMenu.hidden = false;
    el.profilePointEdit.hidden = true;
    var trustArrows = document.createElement('button');
    trustArrows.id = 'groupTrustArrows';
    trustArrows.type = 'button';
    trustArrows.className = 'button secondary';
    trustArrows.textContent = 'Стрелки доверия';
    trustArrows.setAttribute('aria-pressed', 'true');
    trustArrows.addEventListener('click', function () {
      var shown = trustArrows.getAttribute('aria-pressed') !== 'true';
      el.map.classList.toggle('group-trust-arrows-hidden', !shown);
      trustArrows.setAttribute('aria-pressed', String(shown));
    });
    el.profilePointControl.appendChild(trustArrows);
    var groupSearch = document.createElement('details');
    groupSearch.className = 'group-search';
    groupSearch.innerHTML = '<summary class="button secondary" aria-label="Поиск на карте" title="Поиск на карте">⌕</summary>' +
      '<div class="group-search-body"><form><label for="groupMapQuery">Имя, встреча или место</label>' +
      '<input type="search" id="groupMapQuery" autocomplete="off">' +
      '<button class="button secondary" type="submit">Показать совпадения</button><p role="status"></p></form></div>';
    el.profilePointMenu.appendChild(groupSearch);
    var mapQuery = groupSearch.querySelector('#groupMapQuery');
    var searchStatus = groupSearch.querySelector('[role="status"]');
    groupSearch.querySelector('form').addEventListener('submit', function (event) {
      event.preventDefault();
      var query = mapQuery.value.trim().toLocaleLowerCase();
      if (eveningActive) {
        state.eveningQuery = query;
        if (state.renderEvening) state.renderEvening();
      } else {
        state.groupQuery = query;
        document.body.classList.toggle('group-people-search-active', Boolean(query));
        if (state.renderGroupMarkers) state.renderGroupMarkers(true);
      }
      var coords = eveningActive ? meetupEventMarkers.filter(function (event) {
        return event.matchesFilter;
      }).map(function (event) { return event.coords; }) : (state.groupSearchPoints || function () { return []; })();
      searchStatus.textContent = coords.length ? '' : 'Ничего не найдено';
      if (!coords.length) return;
      state.groupMapInteracted = true;
      fitMapPoints(coords);
      groupSearch.open = false;
      groupSearch.querySelector('summary').focus();
    });
    mapQuery.addEventListener('input', function () { searchStatus.textContent = ''; });
    if (window.createMapAddressSearch) {
      var addressSearch = window.createMapAddressSearch({
        panel: groupSearch.querySelector('.group-search-body'),
        input: mapQuery,
        selectPoint: function (lat, lng) {
          state.groupMapInteracted = true;
          var center = state.map.getCenter();
          state.map.setView([lat, lng + 360 * Math.round((center.lng - lng) / 360)], Math.max(state.map.getZoom(), 15), { animate: false });
          groupSearch.open = false;
          groupSearch.querySelector('summary').focus();
        }
      });
      groupSearch.addEventListener('toggle', function () {
        if (groupSearch.open) addressSearch.open();
        else addressSearch.close();
      });
    }
    el.groupGraphLink.href = (/(^|\.)doverabot\.ru$/i.test(window.location.hostname)
      ? 'https://d3.doverabot.ru/' : '/graph/') + '?tgr=' + encodeURIComponent(chatId);
    el.groupGraphLink.hidden = true;
    el.groupSphereCurrent.setAttribute('aria-current', 'true');
    el.groupPeople.hidden = true;
    el.groupEvening.hidden = true;
    var previousMapTab = null;
    var datingVisibleUuids = [];
    var datingVisiblePoints = [];
    var groupFit = $('groupFit');
    groupFit.onclick = function () {
      if (state.mapPointPicker) return;
      if (document.body.classList.contains('dating-map-active')) {
        state.groupMapInteracted = true;
        fitMapPoints(withServiceOwnPoint(datingVisiblePoints));
        return;
      }
      if (state.groupEveningVisible && state.fitEveningMap) {
        state.fitEveningMap();
        return;
      }
      state.groupMapInteracted = true;
      if (state.fitGroupMap) state.fitGroupMap();
    };
    function updateDatingTrustLinks() {
      var nodes = state.groupData && state.groupData.nodes || [];
      var links = state.groupData && state.groupData.links || [];
      var visible = new Set(datingVisibleUuids);
      if (state.auth && state.auth.user_uuid) visible.add(state.auth.user_uuid);
      var visibleIds = new Set(nodes.filter(function (node) { return visible.has(node.uuid); }).map(function (node) { return String(node.id); }));
      links.forEach(function (link, index) {
        var show = visibleIds.has(String(link.source)) && visibleIds.has(String(link.target));
        ['link-', 'arrow-'].forEach(function (prefix) {
          var layer = state.markers[prefix + index];
          var element = layer && layer.getElement && layer.getElement();
          if (element) element.classList.toggle('dating-link-visible', show);
        });
      });
    }
    state.updateDatingTrustLinks = updateDatingTrustLinks;
    var dating = window.datingMap.attach({
      startParam: datingStartParam,
      request: datingRequest,
      openProfilePointPicker: openProfilePointPicker,
      ownPointPopup: groupOwnPointPopup,
      hostOwnMarker: true,
      saveProfileDetails: saveDatingProfileDetails,
      getParticipantPhotos: function () {
        return new Map((state.groupData?.nodes || []).map(function (node) { return [node.uuid, node.photo]; }));
      },
      subscribe: subscribeDating,
      sharedMap: state.map,
      onCancelPoint: function () { (previousMapTab || el.groupPeople).click(); },
      onVisibleParticipants: function (uuids, points = [], ownPoint) {
        datingVisibleUuids = uuids;
        datingVisiblePoints = points;
        if (!state.serviceOwnProfile && state.datingOwnPoint !== ownPoint) {
          state.datingOwnPoint = ownPoint;
          renderServiceOwnPoint();
        }
        groupFit.hidden = !state.serviceOwnMarker && !points.length;
        updateDatingTrustLinks();
      },
      getMapCenter: function () {
        return { center: state.map.getCenter(), zoom: state.map.getZoom() };
      },
      onClose: function (_camera, restoreTab) {
        document.body.classList.remove('dating-map-active');
        datingVisiblePoints = [];
        state.datingOwnPoint = null;
        groupFit.hidden = !state.groupFitAvailable;
        renderServiceOwnPoint();
        el.groupDating.setAttribute('aria-pressed', 'false');
        if (restoreTab) (previousMapTab || el.groupPeople).click();
      }
    });
    el.groupDating.addEventListener('click', function () {
      if (el.groupDating.getAttribute('aria-pressed') === 'true') return;
      previousMapTab = [el.groupPeople, el.groupEvening].find(function (tab) {
        return tab.getAttribute('aria-pressed') === 'true';
      });
      if (previousMapTab) previousMapTab.setAttribute('aria-pressed', 'false');
      if (eveningActive) {
        leaveEvening();
        Object.keys(state.markers).forEach(function (key) { state.markers[key].addTo(state.map); });
      }
      state.map.closePopup();
      document.body.classList.add('dating-map-active');
      renderServiceOwnPoint();
      groupFit.hidden = !state.serviceOwnMarker;
      if (state.serviceOwnMarker) state.map.panTo(state.serviceOwnMarker.getLatLng());
      el.groupDating.setAttribute('aria-pressed', 'true');
      dating.open();
    });
    el.groupPeople.addEventListener('click', function () { dating.close(false); });
    el.groupEvening.addEventListener('click', function () { dating.close(false); });
    setText(el.profilePointEdit.firstElementChild || el.profilePointEdit, 'Я здесь');
    var meetupAdd = document.createElement('button');
    meetupAdd.type = 'button';
    meetupAdd.id = 'meetupAdd';
    meetupAdd.className = 'button secondary';
    meetupAdd.textContent = '+';
    meetupAdd.setAttribute('aria-label', 'Добавить встречу');
    meetupAdd.title = 'Добавить встречу';
    meetupAdd.hidden = true;
    var groupOffersActive = false;
    function openMeetupBotLink(href) {
      var webApp = window.Telegram && window.Telegram.WebApp;
      if (!webApp || typeof webApp.openTelegramLink !== 'function') return false;
      try {
        webApp.openTelegramLink(href);
        return true;
      } catch (error) {
        return false;
      }
    }
    function bindMeetupBotLink(link) {
      link.addEventListener('click', function (event) {
        if (openMeetupBotLink(link.href)) event.preventDefault();
      });
    }
    meetupAdd.addEventListener('click', function () { openMeetupPointPicker(); });
    var meetupFilter = document.createElement('select');
    meetupFilter.setAttribute('aria-label', 'Какие встречи показывать');
    meetupFilter.className = 'button secondary';
    meetupFilter.style.minHeight = '48px';
    var meetupFilters = [['all', 'Все встречи'], ['liked', 'Нравятся'], ['excluded', 'Исключённые'], ['mine', 'Мои встречи']];
    meetupFilters
      .forEach(function (item) {
        var option = document.createElement('option');
        option.value = item[0];
        option.textContent = item[1];
        meetupFilter.appendChild(option);
      });
    meetupFilter.value = 'all';
    var meetupOwnStatus = document.createElement('select');
    meetupOwnStatus.setAttribute('aria-label', 'Статус моих встреч');
    meetupOwnStatus.className = 'button secondary';
    meetupOwnStatus.style.minHeight = '48px';
    [['all', 'Все статусы'], ['enabled', 'Включённые'], ['disabled', 'Выключенные'], ['archived', 'Архив']]
      .forEach(function (item) {
        var option = document.createElement('option');
        option.value = item[0];
        option.textContent = item[1];
        meetupOwnStatus.appendChild(option);
      });
    meetupOwnStatus.value = 'all';
    var eveningBounds = [];
    state.fitEveningMap = function () {
      if (state.mapPointPicker || eveningBounds === null) return;
      state.groupMapInteracted = true;
      fitMapPoints(withServiceOwnPoint(eveningBounds));
    };
    el.meetupFilter = meetupFilter;
    function applyMeetupFilter() {
      meetupResult.hidden = true;
      renderServiceOwnPoint();
      return reloadMeetupSelection();
    }
    meetupFilter.addEventListener('change', applyMeetupFilter);
    meetupOwnStatus.addEventListener('change', reloadMeetupSelection);
    meetupFilter.hidden = meetupOwnStatus.hidden = true;
    var eventFilters = document.createElement('details');
    eventFilters.className = 'group-map-sources';
    eventFilters.hidden = true;
    var eventFilterToggle = document.createElement('summary');
    eventFilterToggle.textContent = 'Фильтры';
    var eventFilterOptions = document.createElement('div');
    eventFilterOptions.className = 'group-map-filter-options';
    var eventReset = document.createElement('button');
    eventReset.className = 'button secondary';
    eventReset.textContent = 'Сбросить';
    eventReset.addEventListener('click', function () {
      meetupFilter.value = meetupOwnStatus.value = 'all';
      applyMeetupFilter();
    });
    eventFilterOptions.append(meetupFilter, meetupOwnStatus, eventReset);
    eventFilters.append(eventFilterToggle, eventFilterOptions);
    function setActiveFilter(toggle, active) {
      toggle.classList.toggle('filters-active', active);
      toggle.setAttribute('aria-label', active ? 'Фильтры, есть активные' : 'Фильтры');
    }
    function updateEventFilterToggle() {
      setActiveFilter(eventFilterToggle, meetupFilter.value !== 'all');
    }

    var eveningActive = false, eveningBotUsername = '';
    var eveningMarkers = [], eveningTimer, eveningRequest = 0, eveningOwn = false, eveningOwnCoords = null, eveningBot;
    var meetupEventMarkers = [];
    var meetupRadius = 50000;

    function meetupInBounds(bounds, coords) {
      if (coords[0] < bounds.getSouth() || coords[0] > bounds.getNorth()) return false;
      var longitude = coords[1] + 360 * Math.ceil((bounds.getWest() - coords[1]) / 360);
      return longitude <= bounds.getEast();
    }

    function renderMeetupFilterCounts() {
      var filter = meetupFilter.value;
      var bounds = state.map.getBounds();
      var available = meetupEventMarkers.filter(function (event) { return event.matchesFilter; });
      var shown = available.filter(function (event) { return meetupInBounds(bounds, event.coords); }).length;
      meetupFilters.forEach(function (item, index) {
        meetupFilter.options[index].textContent = item[1] + (item[0] === filter && meetupData ?
          ' (' + shown + ' / ' + available.length + ')' : '');
      });
    }
    var meetupData, meetupBusy = false, eveningChatId = '', eveningSelection = 0, eveningFitDone = false;
    var meetupStatus = document.createElement('p');
    meetupStatus.setAttribute('role', 'status');
    var meetupGo = document.createElement('button');
    meetupGo.id = 'meetupGo';
    meetupGo.type = 'button';
    meetupGo.className = 'button primary';
    meetupGo.textContent = 'Пойти';
    meetupGo.hidden = true;
    var meetupResult = document.createElement('div');
    meetupResult.id = 'meetupResult';
    meetupResult.hidden = true;
    var meetupResultClose = document.createElement('button');
    meetupResultClose.type = 'button';
    meetupResultClose.className = 'button secondary';
    meetupResultClose.textContent = 'Закрыть';
    meetupResultClose.addEventListener('click', function () {
      meetupResult.hidden = true;
      meetupGo.focus();
    });
    meetupResult.appendChild(meetupStatus);
    meetupResult.appendChild(meetupResultClose);
    var meetupActions = document.createElement('div');
    meetupActions.id = 'meetupActions';
    meetupActions.append(meetupAdd, meetupGo);
    document.body.appendChild(meetupActions);
    document.body.appendChild(meetupResult);
    function validEveningChat(id) {
      return /^-?[1-9]\d*$/.test(id || '');
    }
    function offerGroupChat() {
      var params = groupMapParams();
      if (!personalEntry || params.scope !== 'custom') return '';
      var sources = params.sources.split(',');
      var groups = params.group_ids.split(',');
      if (sources.includes('all') || sources.includes('mine') || groups.length !== 1) return '';
      return validEveningChat(groups[0]) ? groups[0] : '';
    }

    function chooseEveningChat() {
      var launchChat = chatId || (!personalEntry && state.groupChatInstance ? launchGroupId : '');
      if (validEveningChat(launchChat)) {
        eveningChatId = launchChat;
        eveningControls();
        return loadEvening();
      }
      return loadEvening();
    }
    meetupGo.addEventListener('click', async function () {
      if (!eveningActive || !meetupData || meetupBusy) return;
      var ownCoords = serviceCoordinates(state.serviceOwnPoint);
      if (!ownCoords) {
        meetupStatus.textContent = 'Укажите свою точку на карте, чтобы подобрать встречу.';
        meetupResult.hidden = false;
        return;
      }
      meetupBusy = true;
      meetupGo.disabled = true;
      meetupResult.hidden = true;
      var request = eveningRequest, result;
      var center = window.L.latLng(ownCoords);
      var nearbyBounds = center.toBounds(meetupRadius * 2);
      var bounds = state.map.getZoom() > state.map.getBoundsZoom(nearbyBounds) ? state.map.getBounds() : null;
      if (bounds) {
        var viewportLongitude = (bounds.getWest() + bounds.getEast()) / 2;
        var longitude = ownCoords[1] + 360 * Math.round((viewportLongitude - ownCoords[1]) / 360);
        var nearest = [
          Math.max(bounds.getSouth(), Math.min(bounds.getNorth(), ownCoords[0])),
          Math.max(bounds.getWest(), Math.min(bounds.getEast(), longitude))
        ];
        if (center.distanceTo(nearest) > meetupRadius) bounds = null;
      }
      if (!bounds) state.map.fitBounds(nearbyBounds, { animate: false });
      var visibleEventIds = meetupEventMarkers.filter(function (event) {
        return event.matchesFilter && center.distanceTo(event.coords) <= meetupRadius &&
          (!bounds || meetupInBounds(bounds, event.coords));
      }).map(function (event) { return event.id; });
      try {
        var response = await serviceAuthRequest('/api/group/evening/meetups/', {
          method: 'POST', json: Object.assign(groupMapParams(), {
            action: 'go', scope: 'world', participate: true, visible_event_ids: visibleEventIds
          })
        });
        if (request !== eveningRequest || !eveningActive) return;
        if (!response.ok || !response.data || !['assigned', 'no_match'].includes(response.data.status)) throw new Error('match failed');
        var assignment = response.data.status === 'assigned' && response.data.assignment;
        if (assignment) {
          meetupData.assignment = assignment;
          renderServiceOwnPoint();
        }
        state.renderEvening();
        var coords = assignment && serviceCoordinates(assignment);
        if (assignment) {
          if (coords) state.map.panTo({ lat: coords[0], lng: coords[1] });
          var event = meetupEventMarkers.find(function (item) { return String(item.id) === String(assignment.id); });
          if (event) event.marker.openPopup();
          return;
        }
        result = 'В этой области нет подходящих встреч.';
      } catch (error) {
        result = 'Не удалось подобрать место. Попробуйте ещё раз.';
      } finally {
        if (request === eveningRequest) {
          meetupBusy = false;
          meetupGo.disabled = false;
        }
      }
      if (request === eveningRequest && eveningActive) {
        meetupResult.hidden = false;
        meetupStatus.textContent = result;
      }
    });
    if (state.map) {
      state.map.zoomControl.getContainer().prepend($('groupFit'));
      state.map.on('moveend', function () {
        if (eveningActive) renderMeetupFilterCounts();
      });
      state.map.on('zoomend', function () {
        if (state.renderGroupMarkers) state.renderGroupMarkers();
        if (eveningActive && state.renderEvening) {
          window.clearTimeout(eveningTimer);
          state.renderEvening();
        }
      });
    }
    function loadEveningBot() {
      if (!eveningBot && !eveningBotUsername) {
        eveningBot = loadBotData().then(function (username) {
          if (/^[A-Za-z0-9_]+$/.test(username || '')) eveningBotUsername = username;
        }).catch(function () {}).finally(function () {
          eveningBot = null;
          eveningControls();
        });
        eveningControls();
      }
      return eveningBot;
    }
    function eveningControls() {
      el.eveningEdit.hidden = true;
      var authenticated = state.auth && state.auth.auth_token;
      var eventsActive = eveningActive && !groupOffersActive;
      document.body.classList.toggle('events-map-active', eventsActive);
      groupSearch.hidden = groupOffersActive;
      if (groupSearch.hidden) groupSearch.open = false;
      searchStatus.textContent = '';
      meetupAdd.hidden = !eventsActive || !authenticated;
      if (!eventsActive) meetupResult.hidden = true;
      var mine = meetupFilter.value === 'mine';
      eventFilters.hidden = !eventsActive || !authenticated;
      if (eventFilters.hidden) eventFilters.open = false;
      meetupFilter.hidden = eventFilters.hidden;
      meetupOwnStatus.hidden = meetupFilter.hidden || !mine;
      updateEventFilterToggle();
      meetupGo.hidden = !eventsActive || !meetupData || mine;
    }

    function reloadMeetupSelection() {
      eveningFitDone = false;
      return loadEvening();
    }

    function eveningEventIcon(place, assigned) {
      return eveningPointIcon(place, ' evening-event' + (place.liked ? ' evening-event-liked' : '') +
        (assigned ? ' evening-event-assigned' : ''));
    }

    function eveningEventUrl(id) {
      return 'https://t.me/' + encodeURIComponent(eveningBotUsername) + '?startapp=' + encodeURIComponent('e_' + id);
    }

    function meetupCard(place, params, request, marker, assignedEvent) {
      var card = document.createElement('div');
      card.style.maxHeight = '60vh';
      card.style.overflowY = 'auto';
      var heading = document.createElement('strong');
      heading.textContent = place.title || place.address;
      card.appendChild(heading);
      if (place.title && place.address && place.title !== place.address) {
        var address = document.createElement('p');
        address.textContent = place.address;
        card.appendChild(address);
      }
      var status = document.createElement('p');
      status.setAttribute('role', 'status');
      var readOnly = params.shared && place.read_only;
      var actions = document.createElement('div');
      actions.className = 'meetup-card-actions';
      var placeStatus = place.owned ? { enabled: 'Включён', disabled: 'Выключен', archived: 'В архиве' }[place.status] || '' : '';
      status.textContent = readOnly ? 'Встреча выключена. Выбрать её сейчас нельзя.' : placeStatus;
      card.appendChild(actions);
      card.appendChild(status);
      function addAction(label, action, fields, pressed) {
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'button secondary';
        button.textContent = label;
        button.style.minHeight = '48px';
        if (typeof pressed === 'boolean') button.setAttribute('aria-pressed', String(pressed));
        button.addEventListener('click', async function () {
          if (request !== eveningRequest || !eveningActive) return;
          if (action === 'move') {
            openMeetupPointPicker(place);
            return;
          }
          var likeAction = action === 'place' && fields.mark === 'liked';
          if (likeAction) fields.value = !place.liked;
          var hadFocus = document.activeElement === button;
          Array.from(actions.children).forEach(function (control) { control.disabled = true; });
          try {
            var managementAction = action === 'toggle' || action === 'archive' || action === 'move';
            var sharedAction = params.shared && !managementAction;
            var response = await serviceAuthRequest('/api/group/evening/meetups/', {
              method: 'POST', json: Object.assign({}, sharedAction || !params.shared ? params : {},
                fields, { action: action }, sharedAction ? { public_id: place.public_id } : { event_id: place.id },
                place.owned && !sharedAction && action === 'place' ? { mine: true } : {})
            });
            if (!response.ok) throw response;
            if (request !== eveningRequest || !eveningActive) return;
            var marks = response.data || {};
            var liked = typeof marks.liked === 'boolean' ? marks.liked : fields && fields.value;
            if (likeAction && (meetupFilter.value !== 'liked' || liked) &&
                (typeof marks.excluded !== 'boolean' || marks.excluded === Boolean(place.excluded))) {
              place.liked = liked;
              marker.setIcon(eveningEventIcon(place, assignedEvent));
              button.setAttribute('aria-pressed', String(liked));
              status.textContent = placeStatus;
            } else {
              await loadEvening();
              return;
            }
          } catch (error) {
            var uncertain = mapWriteOutcomeUncertain(error);
            status.textContent = '';
            window.showMiniAppError(status, {
              title: 'Не удалось сохранить изменение.', operation: 'Изменение встречи', error: error,
              retry: uncertain ? loadEvening : undefined
            });
            if (uncertain) return;
          }
          Array.from(actions.children).forEach(function (control) { control.disabled = false; });
          if (hadFocus && document.activeElement === document.body && button.isConnected) button.focus({ preventScroll: true });
        });
        actions.appendChild(button);
        return button;
      }
      if (!readOnly && place.status === 'enabled') {
        addAction('Нравится', 'place', { mark: 'liked', value: !place.liked }, Boolean(place.liked));
        addAction('Исключить', 'place', { mark: 'excluded', value: !place.excluded }, Boolean(place.excluded));
      }
      if (place.owned && place.status !== 'archived') {
        addAction('Активен', 'toggle', { value: place.status !== 'enabled' }, place.status === 'enabled');
        addAction('Архивировать', 'archive');
        addAction('Изменить место', 'move');
      }
      if (!readOnly && place.status !== 'archived') {
        var shareLabel = 'Поделиться встречей';
        var shareIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V3m-5 5 5-5 5 5M5 12v8a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-8"/></svg>';
        var link = document.createElement('a');
        link.className = 'button secondary service-share';
        link.setAttribute('aria-label', shareLabel);
        link.title = shareLabel;
        link.innerHTML = shareIcon;
        link.target = '_blank';
        link.rel = 'noopener';
        bindMeetupBotLink(link);
        function setShareLink() {
          var shareUrl = eveningEventUrl(place.public_id);
          link.href = 'https://t.me/share/url?url=' + encodeURIComponent(shareUrl);
          link.hidden = false;
        }
        actions.appendChild(link);
        if (eveningBotUsername) {
          setShareLink();
        } else {
          link.hidden = true;
          var retry = document.createElement('button');
          retry.type = 'button';
          retry.className = link.className;
          retry.setAttribute('aria-label', shareLabel);
          retry.title = shareLabel;
          retry.innerHTML = shareIcon;
          retry.hidden = false;
          retry.addEventListener('click', async function () {
            if (request !== eveningRequest || !eveningActive || retry.disabled) return;
            Array.from(actions.children).forEach(function (control) { control.disabled = true; });
            try {
              if (!eveningBotUsername) await loadEveningBot();
              if (request !== eveningRequest || !eveningActive) return;
              if (!eveningBotUsername) {
                status.textContent = 'Ссылка недоступна. Повторите попытку.';
                return;
              }
              setShareLink();
              status.textContent = placeStatus;
              retry.hidden = true;
              if (!openMeetupBotLink(link.href)) link.focus();
            } catch (error) {
              status.textContent = 'Ссылка недоступна. Повторите попытку.';
            } finally {
              Array.from(actions.children).forEach(function (control) { control.disabled = false; });
            }
          });
          actions.appendChild(retry);
        }
      }
      var coords = serviceCoordinates(place);
      if (coords && place.status !== 'archived') {
        var locationLabel = 'Поделиться точкой';
        var location = document.createElement('a');
        location.className = 'button secondary service-share';
        location.hidden = false;
        location.setAttribute('aria-label', locationLabel);
        location.title = locationLabel;
        location.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></svg>';
        location.target = '_blank';
        location.rel = 'noopener';
        var pointUrl = 'https://www.openstreetmap.org/?mlat=' + coords[0] + '&mlon=' + coords[1] + '#map=18/' + coords.join('/');
        location.href = 'https://t.me/share/url?url=' + encodeURIComponent(pointUrl);
        var webApp = window.Telegram && window.Telegram.WebApp;
        var telegramUser = webApp && webApp.initDataUnsafe && webApp.initDataUnsafe.user;
        if (telegramUser && Number.isSafeInteger(telegramUser.id) && telegramUser.id > 0 &&
            typeof webApp.shareMessage === 'function' &&
            (!webApp.isVersionAtLeast || webApp.isVersionAtLeast('8.0'))) {
          location.addEventListener('click', async function (event) {
            event.preventDefault();
            if (request !== eveningRequest || !eveningActive || location.disabled) return;
            location.disabled = true;
            try {
              var response = await serviceAuthRequest('/api/group/evening/meetups/', {
                method: 'POST', json: Object.assign({}, params, { action: 'share_location', telegram_user_id: telegramUser.id },
                  params.shared ? { public_id: place.public_id } : { event_id: place.id },
                  place.owned && !params.shared ? { mine: true } : {})
              });
              if (request !== eveningRequest || !eveningActive) return;
              var prepared = response.data && response.data.prepared_message_id;
              if (!response.ok || typeof prepared !== 'string' || !prepared.trim()) throw new Error('share failed');
              webApp.shareMessage(prepared);
              status.textContent = placeStatus;
            } catch (error) {
              status.textContent = 'Не удалось поделиться точкой. Повторите попытку.';
            } finally {
              location.disabled = false;
            }
          });
        } else {
          bindMeetupBotLink(location);
        }
        actions.appendChild(location);
      }
      return card;
    }
    function clearEvening() {
      eveningRequest++;
      eveningSelection++;
      eveningChatId = '';
      eveningOwn = false;
      eveningOwnCoords = null;
      meetupBusy = false;
      meetupGo.disabled = false;
      meetupData = null;
      meetupResult.hidden = true;
      eveningFitDone = false;
      state.renderEvening = null;
      window.clearTimeout(eveningTimer);
      eveningMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
      eveningMarkers = [];
      meetupEventMarkers = [];
    }
    function leaveEvening() {
      var wasActive = eveningActive;
      eveningActive = false;
      groupOffersActive = false;
      state.groupEveningVisible = false;
      $('groupFit').hidden = !state.groupFitAvailable;
      clearEvening();
      el.groupEvening.setAttribute('aria-pressed', 'false');
      renderSummary();
      eveningControls();
      if (wasActive) {
        el.groupMapFilters.hidden = !state.serviceOwnPoint;
        renderServiceOwnPoint();
      }
    }
    var uncertainMeetupWrites = new Set();
    function openMeetupPointPicker(place) {
      if (!eveningActive || !state.auth || !state.auth.auth_token || state.mapPointPicker) return;
      var selection = eveningSelection, params = groupMapParams();
      var writeKey = JSON.stringify([params, eveningChatId, place ? place.id : null]);
      if (uncertainMeetupWrites.has(writeKey)) {
        setMapError('Проверьте список встреч перед повторным сохранением.', undefined, async function () {
          if (!eveningActive || selection !== eveningSelection) return;
          if (await reloadMeetupSelection() === true && eveningActive && selection === eveningSelection) {
            uncertainMeetupWrites.delete(writeKey);
            setMapStatus('Проверьте список встреч перед повторным сохранением.');
          }
        });
        return;
      }
      var uncertainError;
      openMapPointPicker({
        evening: true,
        coords: place ? serviceCoordinates(place) : null,
        pickOnTap: true,
        titleRequired: !place,
        info: 'Выберите точку на карте и нажмите «Сохранить».',
        write: async function (remove, point) {
          if (!eveningActive || selection !== eveningSelection) throw new Error('group changed');
          if (uncertainMeetupWrites.has(writeKey)) throw uncertainError || new Error('write outcome unknown');
          try {
            var response = await serviceAuthRequest('/api/group/evening/meetups/', {
              method: 'POST', json: Object.assign({}, params, point, place
                ? { action: 'move', event_id: place.id } : { action: 'create' })
            });
            if (!response.ok) throw response;
          } catch (error) {
            if (mapWriteOutcomeUncertain(error)) {
              uncertainError = error;
              uncertainMeetupWrites.add(writeKey);
            }
            throw error;
          }
        },
        refresh: function () {
          if (eveningActive && selection === eveningSelection) return reloadMeetupSelection();
        }
      });
    }

    function editEvening(coords) {
      var eventChat = eveningChatId, selection = eveningSelection;
      var pointWriteUncertain = false;
      if (!eveningActive || !eventChat || !state.auth || !state.auth.auth_token) return;
      openMapPointPicker({
        coords: coords || eveningOwnCoords, keepCenter: eveningOwn && !coords, remove: eveningOwn, evening: true,
        write: async function (remove, point) {
          if (!eveningActive || selection !== eveningSelection) throw new Error('group changed');
          if (pointWriteUncertain) {
            var refreshed = await loadEvening();
            if (!refreshed || !eveningActive || selection !== eveningSelection) throw new Error('load failed');
            var alreadySaved = remove ? !eveningOwn : eveningOwnCoords && eveningOwnCoords[0] === Number(point.latitude) && eveningOwnCoords[1] === Number(point.longitude);
            pointWriteUncertain = false;
            if (alreadySaved) return;
          }
          pointWriteUncertain = true;
          var response = await serviceAuthRequest('/api/group/evening/', {
            method: remove ? 'DELETE' : 'PUT', json: remove ? { chat_id: eventChat } : Object.assign({ chat_id: eventChat }, point)
          });
          if (response.status >= 400 && response.status < 500) pointWriteUncertain = false;
          if (!response.ok) throw response;
          pointWriteUncertain = false;
        },
        refresh: function () { if (eveningActive && selection === eveningSelection) return loadEvening(); }
      });
    }
    function openOfferSphere(offer) {
      var seen = new Set();
      var nodes = [offer.author || {}].concat(offer.participants || []).filter(function (person) {
        var id = String(person.user_id == null ? '' : person.user_id);
        if (!id || seen.has(id)) return false;
        seen.add(id);
        return true;
      }).map(function (person, index) {
        var name = (person.name || 'Участник') + (index === 0 ? ' — автор' : (person.interested ? ' — интересно' : '') + (person.booked ? ' — бронь' : ''));
        return { id: person.user_id, first_name: name, title: name, icon: person.photo_url || '', photo: person.photo_url || '' };
      });
      state.groupSphereOffer = { nodes: nodes, links: (offer.links || []).filter(function (link) {
        return seen.has(String(link.source)) && seen.has(String(link.target));
      }).map(function (link) { return { source: link.source, target: link.target, attitude: 't' }; }) };
      if (state.mapPointPicker) closeMapPointPicker(false);
      showGroupSphere();
    }
    function showGroupSphere() {
      setText(el.groupSphereBack, state.groupSphereOffer ? 'Места на вечер' : 'Кто где');
      el.groupSphereCurrent.setAttribute('aria-current', state.groupSphereOffer ? 'false' : 'true');
      el.groupSphereEvening.setAttribute('aria-current', 'false');
      el.groupSphereCurrent.hidden = !state.groupData;
      closeGroupMenu();
      if (!el.groupSphereFrame.getAttribute('src')) {
        setText(el.groupSphereStatus, 'Загрузка сферы…');
        el.groupSphereFrame.src = './group-sphere/?group_embed=1&' +
          (chatId ? 'tgr=' + encodeURIComponent(chatId) : 'f=0');
        window.setTimeout(function () {
          if (!state.groupSphereReady) {
            el.groupSphereFrame.removeAttribute('src');
            setText(el.groupSphereStatus, 'Не удалось загрузить сферу. Вернитесь на карту и попробуйте снова.');
          }
        }, 15000);
      } else if (state.groupSphereReady) {
        el.groupSphereFrame.contentWindow.postMessage({ type: 'group-graph-data', data: state.groupSphereOffer || state.groupSphereData }, window.location.origin);
      }
      el.groupSphere.hidden = false;
      el.groupSphereMenuButton.focus();
    }
    async function loadEveningOffers(eventChat, request) {
      var offers = [], page = 0;
      do {
        if (request !== eveningRequest || !eveningActive) return [];
        var response = await serviceAuthRequest('/api/service/map', { params: { group_chat_id: eventChat, page: page } });
        if (!response.ok || !response.data) throw new Error('offers failed');
        offers = offers.concat(response.data.offers || []);
        page = response.data.next_page;
      } while (page !== null && page !== undefined);
      return offers;
    }
    function renderEveningOffers(offers, eventChat, request) {
      var occupied = [];
      function place(coords, preferred) {
        var origin = state.map.latLngToLayerPoint ? state.map.latLngToLayerPoint(coords) : { x: coords[1] * 1000, y: coords[0] * 1000 };
        var offsets = [preferred, [0, 0], [-48, 0], [48, 0], [-48, -48], [0, -48], [48, -48], [-48, 48], [0, 48], [48, 48], [-96, 0], [96, 0]];
        for (var i = 0; i < offsets.length; i++) {
          var x = origin.x + offsets[i][0], y = origin.y + offsets[i][1];
          if (occupied.some(function (point) { return Math.abs(point[0] - x) < 48 && Math.abs(point[1] - y) < 48; })) continue;
          occupied.push([x, y]);
          return offsets[i];
        }
        return null;
      }
      var groups = {};
      offers.forEach(function (offer) {
        var coords = serviceCoordinates(offer);
        if (!coords) return;
        var key = coords.join(',');
        (groups[key] || (groups[key] = [])).push(offer);
      });
      var groupPopups = {};
      offers.forEach(function (offer) {
        var coords = serviceCoordinates(offer);
        if (!coords) return;
        var key = coords.join(','), crowded = groups[key].length > 3;
        var author = offer.author || {}, people = offer.participants || [];
        var popup = document.createElement('div');
        var title = document.createElement('strong');
        title.textContent = offer.title || 'Предложение';
        popup.appendChild(title);
        var interest = document.createElement('button');
        interest.className = 'button secondary';
        interest.type = 'button';
        var mine = people.some(function (person) { return person.is_self && person.interested; });
        interest.textContent = mine ? 'Убрать интерес' : 'Интересно';
        interest.addEventListener('click', async function () {
          interest.disabled = true;
          try {
            if (request !== eveningRequest || !eveningActive) return;
            var response = await serviceAuthRequest('/api/group/evening/', { method: mine ? 'DELETE' : 'PUT', json: { chat_id: eventChat, offer_sid: offer.offer_sid } });
            if (!response.ok) throw response;
            if (request === eveningRequest && eveningActive) await loadEvening();
          } catch (error) {
            if (request === eveningRequest && eveningActive) {
              var uncertain = mapWriteOutcomeUncertain(error);
              if (!uncertain) interest.disabled = false;
              setMapError('Не удалось сохранить интерес.', error, uncertain ? loadEvening : undefined);
            }
          }
        });
        popup.appendChild(interest);
        var bookingUrl = offer.booking_url || (state.botUsername && ((offer.kind === 'service' && offer.offer_sid) || (offer.kind === 'rental' && offer.uuid)) ? 'https://t.me/' + encodeURIComponent(state.botUsername) + '?start=' + (offer.kind === 'service' ? 'svc-' + encodeURIComponent(offer.offer_sid) : 'rent-' + encodeURIComponent(offer.uuid)) : '');
        if (bookingUrl) {
          var booking = document.createElement('a');
          booking.className = 'button secondary';
          booking.href = bookingUrl;
          booking.target = '_blank';
          booking.rel = 'noopener';
          booking.textContent = author.is_self ? 'Открыть предложение' : 'Открыть бронь';
          popup.appendChild(booking);
        }
        var details = document.createElement('div');
        var names = {};
        [author].concat(people).forEach(function (person, index) {
          names[String(person.user_id)] = person.name || 'Участник';
          var row = document.createElement('p');
          row.textContent = (person.name || 'Участник') + (index === 0 ? ' — автор' : (person.interested ? ' — интересно' : '') + (person.booked ? ' — бронь' : ''));
          details.appendChild(row);
        });
        (offer.links || []).forEach(function (link) {
          if (!names[String(link.source)] || !names[String(link.target)]) return;
          var row = document.createElement('p');
          row.textContent = names[String(link.source)] + ' → ' + names[String(link.target)];
          details.appendChild(row);
        });
        var more = document.createElement('button');
        more.type = 'button';
        more.className = 'button secondary';
        more.textContent = '+' + people.length;
        more.addEventListener('click', function () { openOfferSphere(offer); });
        if (people.length) popup.appendChild(more);
        popup.appendChild(details);
        if (crowded && groupPopups[key]) { groupPopups[key].appendChild(popup); return; }
        if (crowded) {
          var list = document.createElement('div');
          list.appendChild(popup);
          groupPopups[key] = list;
          popup = list;
        }
        var icon = participantMarkerIcon({ first_name: author.name || offer.title, photo: author.photo_url }, 'evening-author evening-touch', false);
        if (crowded) {
          var badge = document.createElement('span');
          badge.className = 'evening-offer-count';
          badge.textContent = String(groups[key].length);
          (icon.options || icon).html.appendChild(badge);
        }
        var authorOffset = place(coords, [0, 0]) || [0, 0];
        (icon.options || icon).iconSize = [48, 48];
        (icon.options || icon).iconAnchor = [24 - authorOffset[0], 24 - authorOffset[1]];
        eveningMarkers.push(window.L.marker(coords, { title: crowded ? groups[key].length + ' предложений' : offer.title || 'Предложение', icon: icon }).addTo(state.map).bindPopup(popup));
        if (crowded) return;
        var markerPeople = people.filter(function (person) {
          return author.user_id == null || String(person.user_id) !== String(author.user_id);
        });
        var visible = 0;
        markerPeople.slice(0, 3).forEach(function (person, index) {
          var offset = place(coords, [(index - 1) * 48, -48]);
          if (!offset) return;
          var personIcon = participantMarkerIcon({ first_name: person.name, photo: person.photo_url }, 'evening-touch', false);
          (personIcon.options || personIcon).iconSize = [48, 48];
          (personIcon.options || personIcon).iconAnchor = [24 - offset[0], 24 - offset[1]];
          eveningMarkers.push(window.L.marker(coords, { title: person.name || 'Участник', icon: personIcon }).addTo(state.map).bindPopup(popup));
          visible++;
        });
        if (markerPeople.length > visible) {
          var countOffset = place(coords, [48, 0]) || [96, 48];
          var countIcon = window.L.divIcon({ className: 'service-participant-point evening-count evening-touch', html: '+' + (markerPeople.length - visible), iconSize: [48, 48], iconAnchor: [24 - countOffset[0], 24 - countOffset[1]] });
          var countMarker = window.L.marker(coords, { title: 'Все участники', icon: countIcon }).addTo(state.map).bindPopup(popup);
          if (countMarker.on) countMarker.on('click', function () { openOfferSphere(offer); });
          eveningMarkers.push(countMarker);
        }
      });
    }
    function fitEveningBounds(bounds) {
      eveningBounds = bounds;
      bounds = withServiceOwnPoint(bounds);
      $('groupFit').hidden = !bounds.length;
      if (eveningFitDone || !bounds.length) return;
      eveningFitDone = true;
      fitMapPoints(bounds);
    }

    function eveningPointIcon(point, extraClass) {
      var icon = participantMarkerIcon({ first_name: point.name || point.address, photo: point.photo_url }, 'evening-touch' + (extraClass || ''), false);
      (icon.options || icon).iconSize = [48, 48];
      (icon.options || icon).iconAnchor = [24, 24];
      return icon;
    }
    function filterGroupOffers(offers, params) {
      if (params.scope !== 'custom') return offers;
      var visibleIds = new Set(state.groupData && JSON.stringify(state.loadedGroupParams) === JSON.stringify(params) ?
        state.groupData.nodes.map(function (node) { return String(node.id); }) : []);
      return offers.filter(function (offer) {
        return offer.author && visibleIds.has(String(offer.author.user_id));
      }).map(function (offer) {
        return Object.assign({}, offer, {
          participants: (offer.participants || []).filter(function (person) { return visibleIds.has(String(person.user_id)); })
        });
      });
    }

    async function loadGroupOffers() {
      var eventChat = offerGroupChat();
      if (!eventChat) return;
      var request = ++eveningRequest;
      var params = groupMapParams();
      state.renderEvening = null;
      try {
        var offers = (await Promise.all([loadEveningOffers(eventChat, request), loadEveningBot()]))[0];
        if (request !== eveningRequest || !groupOffersActive) return;
        offers = filterGroupOffers(offers, params);
        state.renderEvening = function () {
          eveningMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
          eveningMarkers = [];
          renderEveningOffers(offers, eventChat, request);
          fitEveningBounds(offers.map(serviceCoordinates).filter(Boolean));
        };
        state.renderEvening();
        setMapStatus(offers.length ? '' : 'У группы пока нет предложений.');
      } catch (error) {
        if (request === eveningRequest && groupOffersActive) {
          setMapError('Не удалось загрузить предложения группы.', error, loadGroupOffers);
        }
      }
    }

    async function loadEvening() {
      if (!eveningActive) return;
      if (groupOffersActive) return loadGroupOffers();
      var eventChat = eveningChatId, request = ++eveningRequest;
      var selectedEvent = sharedEveningEvent;
      var offerParams = groupMapParams();
      var params = Object.assign({}, offerParams, { scope: 'world' });
      var filter = meetupFilter.value, mine = filter === 'mine';
      var offerChat = filter === 'all' ? offerGroupChat() : '';
      eveningControls();
      meetupBusy = false;
      meetupGo.disabled = false;
      try {
        var results = await Promise.all([
          eventChat ? serviceAuthRequest('/api/group/evening/', { params: { chat_id: eventChat } }).catch(function () {}) : null,
          loadEveningBot(),
          serviceAuthRequest('/api/group/evening/meetups/', { params: mine ? Object.assign({}, params, { action: 'mine' }) : params }).catch(function () {}),
          selectedEvent ? serviceAuthRequest('/api/group/evening/meetups/', { params: Object.assign(
            { action: 'shared', event_id: selectedEvent }, sharedEveningToken ? { share_token: sharedEveningToken } : {}
          ) }).catch(function () {}) : null,
          offerChat ? loadEveningOffers(offerChat, request).catch(function () { return null; }) : []
        ]);
        var response = results[0];
        if (request !== eveningRequest || !eveningActive) return;
        var points = response && response.ok && response.data && Array.isArray(response.data.points) ? response.data.points : [];
        var fetchedAt = Date.now();
        var serverNow = Date.parse(response && response.data && response.data.server_time);
        if (!Number.isFinite(serverNow)) serverNow = fetchedAt;
        var meetups = results[2];
        if (!meetups || !meetups.ok || !meetups.data || !Array.isArray(meetups.data.events)) throw meetups || new Error('load failed');
        meetupData = meetups.data;
        var sharedResponse = results[3];
        var sharedEvent = sharedResponse && sharedResponse.ok && sharedResponse.data && sharedResponse.data.event;
        var sharedPlace = sharedEvent && sharedEvent.public_id === selectedEvent ? sharedEvent : null;
        if (selectedEvent && sharedEveningEvent === selectedEvent) sharedEveningEvent = null;
        if (sharedPlace && !meetupData) meetupData = { events: [], assignment: null };
        var expandedEveningCluster;
        var clusterPopup;
        var clusterSections = new Map();
        function renderEvening() {
          if (!eveningActive || request !== eveningRequest) return;
          if (expandedEveningCluster && state.map.getZoom() < expandedEveningCluster.zoom) expandedEveningCluster = undefined;
          if (expandedEveningCluster && clusterPopup) {
            expandedEveningCluster.showPopup = clusterPopup.isOpen();
            clusterSections.forEach(function (section, place) {
              if (section.open) expandedEveningCluster.openCards.add(place);
              else expandedEveningCluster.openCards.delete(place);
            });
          }
          clusterPopup = null;
          clusterSections.clear();
          eveningBounds = null;
          meetupResult.hidden = true;
          eveningMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
          eveningMarkers = [];
          meetupEventMarkers = [];
          var now = serverNow + Date.now() - fetchedAt;
          var offers = offerChat && results[4] ? filterGroupOffers(results[4], offerParams) : [];
          if (offers.length) renderEveningOffers(offers, offerChat, request);
          var bounds = offers.map(serviceCoordinates).filter(Boolean);
          var sharedMarker = null;
          var clusters = new Map();
          var filter = meetupFilter.value;
          var places = (meetupData ? meetupData.events : []).filter(function (place) {
            if (mine && meetupOwnStatus.value !== 'all' && place.status !== meetupOwnStatus.value) return false;
            if (!mine && Boolean(place.excluded) !== (filter === 'excluded')) return false;
            return (filter !== 'liked' || place.liked) &&
              matchesGroupSearch(state.eveningQuery, [place.title, place.address]);
          });
          var sharedPlaceMatches = false;
          if (sharedPlace && (!state.eveningQuery || places.some(function (place) { return String(place.id) === String(sharedPlace.id); }))) {
            places = places.filter(function (place) {
              if (String(place.id) !== String(sharedPlace.id)) return true;
              sharedPlaceMatches = true;
              return false;
            });
            places.unshift(sharedPlace);
          }
          var assignment = meetupData && meetupData.assignment;
          var assignedCoords = assignment ? serviceCoordinates(assignment) : null;
          var assignmentOnEvent = false;
          places.forEach(function (place) {
            var isSharedEvent = sharedPlace === place;
            var coords = serviceCoordinates(place);
            if (!coords) return;
            var assignedEvent = assignedCoords && !place.read_only && !place.excluded &&
              assignment.id != null && String(assignment.id) === String(place.id) &&
              assignedCoords[0] === coords[0] && assignedCoords[1] === coords[1];
            if (assignedEvent) assignmentOnEvent = true;
            bounds.push(coords);
            var marker = window.L.marker(coords, {
              pane: assignedEvent ? ownPointPane() : 'markerPane',
              title: place.title || place.address,
              icon: eveningEventIcon(place, assignedEvent)
            });
            var selectingEvent = false;
            var selectionUncertain = false;
            marker.on('dblclick', async function (event) {
              if (event.originalEvent) window.L.DomEvent.stopPropagation(event.originalEvent);
              if (selectingEvent || selectionUncertain || place.liked || place.read_only || place.status !== 'enabled' || request !== eveningRequest || !eveningActive) return;
              selectingEvent = true;
              try {
                var sharedAction = isSharedEvent;
                var response = await serviceAuthRequest('/api/group/evening/meetups/', {
                  method: 'POST', json: Object.assign({}, sharedAction ? { shared: true } : params, { action: 'place', mark: 'liked', value: true },
                    sharedAction ? { public_id: place.public_id } : { event_id: place.id },
                    place.owned && !sharedAction ? { mine: true } : {})
                });
                if (!response.ok) throw response;
                selectionUncertain = false;
                if (request !== eveningRequest || !eveningActive) return;
                place.liked = true;
                marker.setIcon(eveningEventIcon(place, assignedEvent));
              } catch (error) {
                selectionUncertain = mapWriteOutcomeUncertain(error);
                setMapError('Не удалось сохранить отметку.', error, selectionUncertain ? loadEvening : undefined);
              } finally { selectingEvent = false; }
            });
            var event = { id: place.id, coords: coords, marker: marker, matchesFilter: !isSharedEvent || sharedPlaceMatches,
              place: place };
            meetupEventMarkers.push(event);
            if (isSharedEvent || assignedEvent) {
              marker.bindPopup(meetupCard(place, isSharedEvent ? { shared: true } : params, request, marker, assignedEvent));
              eveningMarkers.push(marker.addTo(state.map));
              if (isSharedEvent) sharedMarker = marker;
              return;
            }
            var pixel = state.map.project(coords);
            var cellX = Math.floor(pixel.x / 48);
            var cellY = Math.floor(pixel.y / 48);
            for (var x = cellX - 1; x <= cellX + 1; x += 1) {
              for (var y = cellY - 1; y <= cellY + 1; y += 1) {
                var nearby = clusters.get(x + ',' + y);
                if (nearby && Math.abs(nearby.pixel.x - pixel.x) < 48 &&
                    Math.abs(nearby.pixel.y - pixel.y) < 48) {
                  nearby.events.push(event);
                  return;
                }
              }
            }
            clusters.set(cellX + ',' + cellY, { pixel: pixel, events: [event] });
          });
          var expandedMarker;
          var expandedEvents = [];
          function clusterCards(events) {
            var cards = document.createElement('div');
            cards.style.maxHeight = '60vh';
            cards.style.overflowY = 'auto';
            events.forEach(function (event) {
              var section = document.createElement('details');
              var label = document.createElement('summary');
              label.textContent = event.place.title || event.place.address;
              section.open = expandedEveningCluster.openCards.has(event.place);
              clusterSections.set(event.place, section);
              section.append(label, meetupCard(event.place, params, request, event.marker, false));
              cards.appendChild(section);
            });
            return cards;
          }
          function openClusterPopup(events, coords) {
            clusterPopup = window.L.popup();
            eveningMarkers.push(clusterPopup);
            clusterPopup.setLatLng(coords).setContent(clusterCards(events)).openOn(state.map);
          }
          if (state.serviceOwnMarker) {
            var spots = Array.from(clusters.values(), function (cluster) {
              return { cluster: cluster, pixel: cluster.pixel, halfWidth: 24, fixed: cluster.events.length === 1 };
            });
            separateOwnMarker(state.map, state.serviceOwnMarker, spots, function (spot, coords) {
              spot.cluster.displayCoords = coords;
            });
          }
          clusters.forEach(function (cluster) {
            var events = cluster.events;
            var first = events[0];
            if (events.length === 1) {
              first.marker.bindPopup(meetupCard(first.place, params, request, first.marker, false));
              eveningMarkers.push(first.marker.addTo(state.map));
              return;
            }
            var title = 'Встречи: ' + events.length;
            var marker = window.L.marker(cluster.displayCoords || first.coords, {
              title: title, alt: title,
              icon: window.L.divIcon({
                className: 'service-evening-point evening-event meetup-cluster',
                html: String(events.length), iconSize: [48, 48], iconAnchor: [24, 24]
              })
            }).addTo(state.map);
            eveningMarkers.push(marker);
            if (expandedEveningCluster) {
              events.forEach(function (event) {
                if (!expandedEveningCluster.places.has(event.place)) return;
                expandedMarker = expandedMarker || marker;
                expandedEvents.push(event);
              });
            }
            marker.on('click', function () {
              var view = clusterView(events.map(function (event) { return event.coords; }), 48);
              var sameZoom = view.zoom === state.map.getZoom();
              expandedEveningCluster = {
                zoom: view.zoom, places: new Set(events.map(function (event) { return event.place; })),
                showPopup: true, openCards: new Set()
              };
              clusterPopup = null;
              state.map.setView(view.center, view.zoom, { animate: false });
              if (sameZoom) renderEvening();
            });
          });
          if (expandedMarker && expandedEveningCluster.showPopup) openClusterPopup(expandedEvents, expandedMarker.getLatLng());
          renderMeetupFilterCounts();
          if (selectedEvent && sharedMarker) {
            eveningFitDone = true;
            state.map.setView(serviceCoordinates(sharedPlace), 16, { animate: false });
            sharedMarker.openPopup();
          }
          var ownPoint = points.find(function (point) {
            var expires = Date.parse(point.expires_at);
            return point.is_self === true && (!Number.isFinite(expires) || expires > now);
          });
          eveningOwnCoords = ownPoint ? serviceCoordinates(ownPoint) : null;
          eveningOwn = Boolean(eveningOwnCoords);
          if (eveningOwnCoords) bounds.push(eveningOwnCoords);
          if (mine) {
            fitEveningBounds(bounds);
            eveningControls();
            if (!state.mapPointPicker) {
              if (meetupData) setMapStatus('');
              else setMapError('Не удалось загрузить мои встречи.');
              if (selectedEvent && !sharedMarker) setMapError('Встреча недоступна на этой карте.');
            }
            return;
          }
          if (assignment) {
            if (filter === 'all' && assignedCoords && !assignmentOnEvent) {
              bounds.push(assignedCoords);
              var assignedAddress = document.createElement('p');
              assignedAddress.textContent = assignment.address;
              eveningMarkers.push(window.L.marker(assignedCoords, {
                pane: ownPointPane(), title: assignment.address, icon: eveningEventIcon({ name: assignment.address }, true)
              }).addTo(state.map).bindPopup(assignedAddress));
            }
            fitEveningBounds(bounds);
            eveningControls();
            if (!state.mapPointPicker) setMapStatus('');
            if (selectedEvent && !sharedMarker && !state.mapPointPicker) setMapError('Встреча недоступна на этой карте.');
            return;
          }
          fitEveningBounds(bounds);
          eveningControls();
          if (!state.mapPointPicker) {
            if (meetupData) setMapStatus('');
            else setMapError('Не удалось загрузить вечерние встречи. Откройте режим повторно.');
            if (selectedEvent && !sharedMarker) setMapError('Встреча недоступна на этой карте.');
          }
        }
        window.clearTimeout(eveningTimer);
        state.renderEvening = renderEvening;
        renderEvening();
        if (offerChat && !results[4] && !state.mapPointPicker) setMapError('Не удалось загрузить предложения группы.');
        selectedEvent = null;
        return true;
      } catch (error) {
        if (request === eveningRequest && eveningActive) {
          $('groupFit').hidden = true;
          setMapError('Не удалось загрузить места на вечер.', error, loadEvening, Boolean(meetupData));
        }
      }
    }
    async function openEvening(showOffers) {
      if (state.mapPointPicker || (showOffers === true && !offerGroupChat())) return;
      var fromPeople = el.groupPeople.getAttribute('aria-pressed') === 'true';
      leaveEvening();
      closeGroupMenu();
      if (state.renderGroupMarkers) state.renderGroupMarkers(true);
      state.serviceMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
      state.serviceMarkers = [];
      Object.keys(state.markers).forEach(function (key) { state.map.removeLayer(state.markers[key]); });
      eveningActive = true;
      groupOffersActive = showOffers === true;
      state.groupEveningVisible = true;
      eveningFitDone = !fromPeople || groupOffersActive;
      el.groupMapFilters.hidden = true;
      el.groupMapFilters.open = false;
      el.profilePointEdit.hidden = Boolean(state.serviceOwnPoint) || !state.auth || !state.auth.auth_token;
      renderServiceOwnPoint();
      el.groupPeople.setAttribute('aria-pressed', 'false');
      el.groupEvening.setAttribute('aria-pressed', String(!groupOffersActive));
      eveningControls();
      if (!state.auth || !state.auth.auth_token) { setMapStatus('Откройте карту из Telegram, чтобы увидеть места на вечер.'); return; }
      setMapStatus(groupOffersActive ? 'Загрузка предложений группы…' : 'Загрузка мест на вечер…');
      await chooseEveningChat();
    }
    el.groupEvening.addEventListener('click', openEvening);
    el.eveningEdit.addEventListener('click', function () { editEvening(); });
    function closeGroupMenu() {
      state.profilePointMenuOpen = false;
      el.profilePointMenu.hidden = false;
      el.profilePointButton.setAttribute('aria-expanded', 'false');
      el.mapMenuButton.setAttribute('aria-expanded', 'false');
      el.mapMenuButton.setAttribute('aria-label', 'Открыть меню карты');
    }
    el.groupPeople.addEventListener('click', function () {
      var wasEvening = eveningActive;
      leaveEvening();
      closeGroupMenu();
      el.profilePointEdit.hidden = Boolean(state.serviceOwnPoint) || !state.auth || !state.auth.auth_token;
      el.groupPeople.setAttribute('aria-pressed', 'true');
      if (!wasEvening) return;
      state.serviceMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
      state.serviceMarkers = [];
      Object.keys(state.markers).forEach(function (key) { state.markers[key].addTo(state.map); });
      renderServiceOwnPoint();
      setMapStatus('');
    });
    el.groupGraphLink.addEventListener('click', function (event) {
      if (!state.groupData) return;
      event.preventDefault();
      var wasEvening = eveningActive;
      leaveEvening();
      if (wasEvening) Object.keys(state.markers).forEach(function (key) { state.markers[key].addTo(state.map); });
      closeGroupMenu();
      el.groupGraphLink.setAttribute('aria-current', 'true');
      el.groupPeople.setAttribute('aria-pressed', 'false');
      state.groupSphereOffer = null;
      showGroupSphere();
    });
    el.groupSphereMenuButton.addEventListener('click', function () {
      el.groupSphereMenu.hidden = !el.groupSphereMenu.hidden;
      el.groupSphereMenuButton.setAttribute('aria-expanded', String(!el.groupSphereMenu.hidden));
    });
    el.groupSphereBack.addEventListener('click', function () {
      el.groupSphere.hidden = true;
      el.groupSphereMenu.hidden = true;
      el.groupSphereMenuButton.setAttribute('aria-expanded', 'false');
      el.groupGraphLink.setAttribute('aria-current', 'false');
      if (state.groupSphereReady) el.groupSphereFrame.contentWindow.postMessage({ type: 'group-graph-data', data: { nodes: [], links: [] } }, window.location.origin);
      if (state.groupSphereOffer) {
        state.groupSphereOffer = null;
        el.groupEvening.focus();
      } else {
        el.groupPeople.click();
        el.groupGraphLink.focus();
      }
      if (state.map) state.map.invalidateSize();
    });
    el.groupSphereCurrent.addEventListener('click', function () {
      if (state.groupSphereOffer && state.groupData) {
        state.groupSphereOffer = null;
        el.groupSphereCurrent.setAttribute('aria-current', 'true');
        el.groupSphereEvening.setAttribute('aria-current', 'false');
        setText(el.groupSphereBack, 'Кто где');
        if (state.groupSphereReady) el.groupSphereFrame.contentWindow.postMessage({ type: 'group-graph-data', data: state.groupSphereData }, window.location.origin);
      }
      el.groupSphereMenu.hidden = true;
      el.groupSphereMenuButton.setAttribute('aria-expanded', 'false');
    });
    el.groupSphereEvening.addEventListener('click', function () {
      el.groupSphereBack.click();
      el.groupEvening.click();
    });
    window.addEventListener('message', function (event) {
      if (event.origin !== window.location.origin || event.source !== el.groupSphereFrame.contentWindow || !event.data) return;
      if (event.data.type === 'group-graph-ready') {
        state.groupSphereReady = true;
        setText(el.groupSphereStatus, '');
        if (state.groupSphereOffer || state.groupSphereData) el.groupSphereFrame.contentWindow.postMessage({ type: 'group-graph-data', data: state.groupSphereOffer || state.groupSphereData }, window.location.origin);
      } else if (event.data.type === 'group-graph-changed' && !state.groupSphereOffer) {
        loadGroupPoints(false);
      }
    });
    async function loadProfile() {
      var loaded = false;
      var failure;
      try { loaded = await loadServiceProfile(function (error) { failure = error; }); }
      catch (error) { failure = error; }
      el.profilePointMenu.hidden = false;
      el.profilePointEdit.hidden = !loaded || Boolean(state.serviceOwnPoint) || eveningActive || !state.auth || !state.auth.auth_token;
      setText(el.profilePointEdit.firstElementChild || el.profilePointEdit, 'Я здесь');
      el.groupProfileRetry.hidden = true;
      if (!loaded) window.showMiniAppError(el.profilePointInfo, {
        title: 'Не удалось загрузить личную точку.', operation: 'Загрузка профиля',
        error: failure || new Error('profile unavailable'), retry: retryProfile
      });
      else window.clearMiniAppError(el.profilePointInfo);
      return loaded;
    }
    async function retryProfile() {
      if (await loadProfile()) {
        el.groupGraphLink.hidden = true;
        el.groupPeople.hidden = false;
        if (state.serviceOwnPoint) await loadGroupPoints(true);
        else openProfilePointPicker();
      }
    }
    el.groupProfileRetry.hidden = true;
    var telegram = window.Telegram && window.Telegram.WebApp;
    if (telegram && telegram.isVersionAtLeast && telegram.isVersionAtLeast('8.0') && telegram.requestFullscreen) {
      try { telegram.requestFullscreen(); } catch (error) { /* Expanded view remains available. */ }
    }
    var authFailed = false;
    var auth = null;
    try {
      auth = await authPromise;
      el.groupDating.hidden = !auth || !auth.auth_token;
    } catch (error) {
      authFailed = true;
    } finally {
      window.clearTimeout(authTimer);
    }
    var guest = auth && auth.group_map_guest;
    if (!groupCard && guest && guest.chat_id === chatId) {
      var publicMapUrl = new URL(guest.url);
      publicMapUrl.searchParams.set('public_map', '1');
      window.location.replace(publicMapUrl.href);
      return;
    }
    state.auth = auth;
    state.groupChatInstance = (groupCard || chatId) && auth ? auth.group_map_instance || '' : '';
    chatId = state.groupChatId = (groupCard || chatId) && auth ? auth.group_map_source || '' : '';
    var hasSource = Boolean(chatId || state.groupChatInstance);
    el.groupEvening.hidden = !auth || !auth.auth_token;
    if (datingStartParam) {
      el.groupDating.hidden = false;
      el.groupDating.click();
    }
    state.groupScope = hasSource ? 'source' : personalEntry && auth && auth.auth_token ? 'personal' : groupCard ? 'mine' : 'all';
    var initialScope = state.groupScope;
    state.groupSourceParams = { filters: '1' };
    var sources = document.createElement('details');
    sources.className = 'group-map-sources';
    sources.hidden = true;
    el.groupMapFilters = sources;
    var summary = document.createElement('summary');
    el.groupMapFilterToggle = summary;
    summary.textContent = 'Фильтры';
    var visibleCount;
    var filterCount = document.createElement('p');
    filterCount.setAttribute('aria-live', 'polite');
    function renderSummary() {
      setActiveFilter(summary, state.groupScope !== initialScope);
      filterCount.hidden = visibleCount === undefined;
      filterCount.textContent = visibleCount === undefined ? '' : 'Точки: ' + visibleCount;
    }
    renderSummary();
    sources.appendChild(summary);
    var filterOptions = document.createElement('div');
    filterOptions.className = 'group-map-filter-options';
    filterOptions.appendChild(filterCount);
    sources.appendChild(filterOptions);
    var groupOptions = document.createElement('div');
    groupOptions.className = 'group-map-source-groups';
    var displayedScope = state.groupScope;
    var displayedParams = state.groupSourceParams;
    var selection = 0;
    var launchGroupId = String(chatId || '');
    eveningControls();
    var groupList = '';
    var optionLabels = new Map();
    el.groupFilterCounts = function (count, counts) {
      visibleCount = count === undefined ? undefined : count + '/' + (counts?.all ?? count);
      renderSummary();
      optionLabels.forEach(function (label, value) {
        var optionCount = counts && counts[value];
        label.text.textContent = label.title +
          (Number.isInteger(optionCount) && optionCount >= 0 ? ' (' + optionCount + ')' : '');
      });
    };
    function sourceCheckbox(value, title, container, selected) {
      var label = document.createElement('label');
      var checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.value = value;
      checkbox.checked = selected;
      label.appendChild(checkbox);
      var text = document.createTextNode(title);
      label.appendChild(text);
      optionLabels.set(value, { title: title, text: text });
      container.appendChild(label);
      return checkbox;
    }
    function checkedValues(container) {
      return Array.from(container.querySelectorAll('input:checked'), function (input) { return input.value; });
    }
    var scopeNames = { all: 'Все точки', personal: 'Личные', mine: 'Мои группы' };
    var scopeOptions = document.createElement('div');
    filterOptions.appendChild(scopeOptions);

    Object.keys(scopeNames).forEach(function (scope) {
      var checkbox = sourceCheckbox(scope, scopeNames[scope], scopeOptions, scope === displayedScope);

    });
    filterOptions.appendChild(groupOptions);
    el.groupOptions = function (groups, resolvedLaunchGroupId) {
      if (resolvedLaunchGroupId) launchGroupId = String(resolvedLaunchGroupId);
      eveningControls();
      var uniqueGroups = new Map();
      groups.forEach(function (group) { uniqueGroups.set(String(group.chat_id), group); });
      groups = Array.from(uniqueGroups.values());
      groups.sort(function (a, b) {
        return Number(String(b.chat_id) === launchGroupId) - Number(String(a.chat_id) === launchGroupId);
      });
      var signature = JSON.stringify([launchGroupId, groups]);
      if (signature === groupList) return;
      groupList = signature;
      groupOptions.querySelectorAll('input').forEach(function (input) { optionLabels.delete(input.value); });
      groupOptions.replaceChildren();
      if (!groups.length) return;
      var groupTitle = document.createElement('strong');
      groupTitle.textContent = 'Конкретные группы';
      groupOptions.appendChild(groupTitle);
      var checkedGroups = state.groupScope === 'source' ?
        [launchGroupId] : (state.groupSourceParams.group_ids || '').split(',');
      var titleCounts = new Map();
      Object.keys(scopeNames).forEach(function (scope) { titleCounts.set(scopeNames[scope], 1); });
      groups.forEach(function (group) {
        var title = group.title || group.chat_id;
        titleCounts.set(title, (titleCounts.get(title) || 0) + 1);
      });
      groups.forEach(function (group) {
        var id = String(group.chat_id);
        var title = group.title || id;
        if (titleCounts.get(title) > 1) title += ' (' + id + ')';
        sourceCheckbox(id, title, groupOptions, checkedGroups.includes(id));
      });
    };
    async function applyGroupFilters(reset) {
      var request = ++selection;
      var groupIds = checkedValues(groupOptions);
      var modes = checkedValues(scopeOptions);
      state.groupScope = reset ? initialScope : 'custom';
      state.groupSourceParams = reset ? { filters: '1' } : { filters: '1', sources: modes.join(','), group_ids: groupIds.join(',') };
      renderSummary();
      var groupLoad = loadGroupPoints(!eveningActive);
      eveningControls();
      var loaded = await groupLoad;
      if (request !== selection) return;
      if (loaded) {
        displayedScope = state.groupScope;
        displayedParams = state.groupSourceParams;
      } else if (request === selection) {
        state.groupScope = displayedScope;
        state.groupSourceParams = displayedParams;
        eveningControls();
        var displayed = displayedScope === 'custom' ?
          (displayedParams.sources + ',' + displayedParams.group_ids).split(',') :
          [displayedScope === 'source' ? launchGroupId : displayedScope];
        sources.querySelectorAll('input').forEach(function (input) { input.checked = displayed.includes(input.value); });
        renderSummary();
      }
    }
    sources.addEventListener('change', function () { return applyGroupFilters(false); });
    var groupReset = document.createElement('button');
    groupReset.className = 'button secondary';
    groupReset.textContent = 'Сбросить';
    groupReset.addEventListener('click', function () {
      filterOptions.querySelectorAll('input').forEach(function (input) {
        input.checked = input.value === (initialScope === 'source' ? launchGroupId : initialScope);
      });
      return applyGroupFilters(true);
    });
    filterOptions.appendChild(groupReset);
    var filters = document.createElement('div');
    filters.className = 'group-map-filters';
    filters.append(sources, eventFilters);
    document.body.appendChild(filters);
    el.groupPointsRetry.addEventListener('click', function () { return loadGroupPoints(true); });
    if (!state.map) { el.groupLoadProgress.hidden = true; setMapError('Карта недоступна. Откройте карту повторно.'); return; }
    var profilePromise = state.auth && state.auth.auth_token && state.auth.user_uuid ? loadProfile() : Promise.resolve(false);
    if (!state.auth || !state.auth.auth_token || !state.auth.user_uuid) {
      var authCode = authTimedOut ? (window.Telegram && window.Telegram.WebApp ? 'auth_timeout' : 'sdk_timeout') : authFailed ? 'unexpected_error' : window.telegram_web_app_auth_error;
      if (!/^(sdk_unavailable|sdk_timeout|init_data_missing|auth_network_error|auth_response_invalid|auth_http_[1-5][0-9]{2}|auth_invalid|auth_hash_invalid|auth_expired|auth_configuration|auth_pending_profile|auth_timeout|unexpected_error)$/.test(authCode || '')) authCode = '';
      if (authTimedOut && typeof window.get_telegram_auth_stage === 'function') {
        var authStage = window.get_telegram_auth_stage();
        if (typeof authStage === 'string' && /^(sdk|request|body|redeem)$/.test(authStage)) authCode += '_' + authStage;
      }
      setText(el.profilePointInfo, authCode === 'auth_expired' ? GROUP_MAP_AUTH_EXPIRED : authCode
        ? (authCode === 'auth_pending_profile' ? 'Не удалось подтвердить профиль Telegram (' : 'Не удалось войти (') +
          authCode + '). Закройте мини-приложение и откройте карту заново из Telegram.'
        : sharedEveningEvent ? 'Откройте ссылку на встречу в Telegram, чтобы увидеть его карточку.'
          : 'Откройте карту из Telegram, чтобы изменить личную точку.');
      if (typeof window.get_telegram_auth_diagnostics === 'function') {
        var diagnostics = document.createElement('pre');
        diagnostics.textContent = window.get_telegram_auth_diagnostics();
        diagnostics.style.whiteSpace = 'pre-wrap';
        diagnostics.style.overflowWrap = 'anywhere';
        el.profilePointInfo.appendChild(diagnostics);
      }
      appendMapErrorCopy(el.profilePointInfo);
      if (!state.profilePointMenuOpen) el.profilePointButton.click();
    }
    var profileLoaded = await profilePromise;
    if (datingStartParam && !state.groupMapInteracted && el.groupDating.getAttribute('aria-pressed') === 'true') {
      var datingOwnPoint = serviceCoordinates(state.serviceOwnPoint);
      if (datingOwnPoint) state.map.panTo(datingOwnPoint);
    }
    if (!datingStartParam && sharedEveningEvent && state.auth && state.auth.auth_token) {
      if (profileLoaded && state.serviceOwnPoint) await loadGroupPoints(true);
      el.groupLoadProgress.hidden = true;
      await openEvening();
      return;
    }
    if (profileLoaded) {
      el.groupGraphLink.hidden = true;
      el.groupPeople.hidden = false;
      if (state.serviceOwnPoint) {
        await loadGroupPoints(true);
        return;
      }
      if (!datingStartParam) openProfilePointPicker();
    }
    el.groupLoadProgress.hidden = true;
  }

  async function initServiceMode() {
    state.serviceMode = true;
    document.body.classList.add('service-mode');
    $('pageTitle').textContent = 'Карта предложений';
    el.serviceControls.hidden = true;
    $('serviceControlsToggle').hidden = true;
    el.serviceControlsBody.hidden = true;
    $('serviceOfferAccordion').hidden = Boolean(!(new URLSearchParams(window.location.search)).get('offer_sid'));
    el.serviceSearch.hidden = true;
    el.serviceSetPoint.hidden = true;
    el.serviceCandidatePin.hidden = true;
    var params = new URLSearchParams(window.location.search);
    state.serviceOfferSid = params.get('offer_sid') || '';
    state.auth = await window.check_auth(false);
    await loadBotData();
    state.map = window.L ? window.L.map(el.map, {
      zoomControl: true,
      scrollWheelZoom: true,
      doubleClickZoom: true
    }).setView(MOSCOW, 10) : null;
    if (state.map && state.map.attributionControl) state.map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
    if (state.map) {
      window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        attribution: '&copy; OpenStreetMap'
      }).addTo(state.map);
      el.serviceSetPoint.disabled = true;
    } else {
      el.map.className = 'fallback-map';
      setMapStatus('Карта недоступна. Нельзя выбрать или сохранить точку.');
      el.serviceSetPoint.disabled = true;
      el.serviceSetPoint.hidden = true;
      el.serviceCandidatePin.hidden = true;
    }
    initServiceViewport();
    var savedLat = Number(params.get('service_lat'));
    var savedLng = Number(params.get('service_lng'));
    var savedZoom = Number(params.get('service_zoom'));
    if (params.has('service_lat') && params.has('service_lng') && Number.isFinite(savedLat) &&
        Number.isFinite(savedLng) && savedLat >= -90 && savedLat <= 90 && savedLng >= -180 && savedLng <= 180) {
      state.serviceCenter = [savedLat, savedLng];
      state.serviceZoom = Number.isFinite(savedZoom) ? savedZoom : 10;
      state.serviceHasViewport = true;
      if (state.map) state.map.setView(state.serviceCenter, state.serviceZoom);
    }
    if (state.auth && state.auth.auth_token && state.auth.user_uuid) {
      var profileLoaded = await loadServiceProfile();
      if (profileLoaded) {
        state.serviceWriteDenied = false;
        setText(el.serviceOwnPointInfo, state.serviceOwnPoint ? 'Точка сохранена' : 'Ваша точка ещё не указана.');
        el.serviceSetPoint.hidden = !state.map;
        setText(el.serviceSetPoint, state.serviceOwnPoint ? 'Изменить точку' : 'Указать точку');
        el.serviceSetPoint.disabled = !state.map;
        if (!state.serviceHasViewport && !state.serviceOfferSid && state.map && state.serviceOwnPoint) {
          state.map.setView(serviceCoordinates(state.serviceOwnPoint), 12);
        }
      } else if (state.serviceWriteDenied) {
        state.serviceWriteDenied = true;
        el.serviceCandidatePin.hidden = true;
        el.serviceSetPoint.hidden = true;
        el.serviceSetPoint.disabled = true;
      }
    } else {
      setMapStatus('Авторизуйтесь через Telegram, чтобы просматривать и сохранять точки.');
      el.serviceSetPoint.disabled = true;
      el.serviceSetPoint.hidden = true;
      el.serviceCandidatePin.hidden = true;
    }
    el.serviceSetPoint.addEventListener('click', openProfilePointPicker);
    try {
      var selected = await requestServiceOffers();
      var coords = serviceCoordinates(selected);
      if (coords && !state.serviceHasViewport && state.map) {
        var ownCoords = serviceCoordinates(state.serviceOwnPoint);
        if (ownCoords) {
          state.map.fitBounds([ownCoords, coords], { padding: [36, 36], maxZoom: 14 });
          updateServiceUrl();
          await requestServiceOffers();
        } else {
          var bounds = state.map.getBounds();
          var inside = coords[0] >= bounds.getSouth() && coords[0] <= bounds.getNorth() &&
            coords[1] >= bounds.getWest() && coords[1] <= bounds.getEast();
          if (!inside) {
          state.map.setView(coords, Math.max(12, state.map.getZoom()));
            updateServiceUrl();
          await requestServiceOffers();
          }
        }
      }
    } catch (error) {
      setMapError('Не удалось загрузить карту предложений.', error);
    }
    if (state.map) {
      state.map.on('moveend', function () {
        if (!state.serviceReady || state.serviceViewportResizing) return;
        updateServiceUrl();
        return requestServiceOffers().catch(function (error) {
          setMapError('Не удалось загрузить карту предложений.', error);
        });
      });
    }
    state.serviceReady = true;
  }

  function bindEvents() {
    el.filterForm.addEventListener('submit', function (event) {
      event.preventDefault();
      state.selectedUuid = '';
      state.viewportBounds = null;
      loadRentals();
    });
    $('viewportButton').addEventListener('click', function () {
      var bounds = currentMapBounds();
      if (!bounds) {
        setMapError('Карта еще не готова.');
        return;
      }
      state.viewportBounds = bounds;
      state.selectedUuid = '';
      loadRentals();
    });
    $('resetButton').addEventListener('click', function () {
      el.filterForm.reset();
      state.selectedUuid = '';
      state.viewportBounds = null;
      loadRentals();
    });
    el.sheetToggle.addEventListener('click', function () {
      setSheetExpanded(!state.sheetExpanded);
    });
  }

  async function init() {
    var datingParam = new URLSearchParams(window.location.search).get('dating');
    if (datingParam === 'invite') {
      var authPromise = window.check_auth(false);
      var standaloneDating = window.datingMap.attach({
        startParam: datingParam,
        standalone: true,
        subscribe: function (refresh) { return subscribeDating(refresh, authPromise); },
        request: async function (path, options) {
          state.auth = await authPromise;
          return datingRequest(path, options);
        }
      });
      standaloneDating.openInviteOnly(function () {
        var gameUrl = new URL(window.location.href);
        gameUrl.searchParams.set('dating', '1');
        window.location.assign(gameUrl.href);
      });
      return;
    }

    el.filterForm = $('filterForm');
    el.map = $('map');
    el.mapStatus = $('mapStatus');
    el.listingList = $('listingList');
    el.listPane = $('listPane');
    el.resultCount = $('resultCount');
    el.stateMessage = $('stateMessage');
    el.botLink = $('botLink');
    el.sheetToggle = $('sheetToggle');

    el.mapPointPicker = $('mapPointPicker');
    el.mapPointSave = $('mapPointSave');
    el.mapPointLocate = $('mapPointLocate');
    el.mapPointCancel = $('mapPointCancel');
    el.mapPointRemove = $('mapPointRemove');
    el.mapPointStatus = $('mapPointStatus');
    el.mapPointToast = $('mapPointToast');
    el.mapPointSave.addEventListener('click', function () { return writeMapPoint(false); });
    el.mapPointCancel.addEventListener('click', function () { closeMapPointPicker(true); });
    el.mapPointRemove.addEventListener('click', function () { return writeMapPoint(true); });
    el.mapMenuButton = $('mapMenuButton');
    el.profilePointControl = $('profilePointControl');
    el.groupGraphLink = $('groupGraphLink');
    el.groupLoadProgress = $('groupLoadProgress');
    el.groupEvening = $('groupEvening');
    el.groupDating = $('groupDating');
    el.eveningEdit = $('eveningEdit');
    el.groupPeople = $('groupPeople');
    el.groupSphere = $('groupSphere');
    el.groupSphereBack = $('groupSphereBack');
    el.groupSphereCurrent = $('groupSphereCurrent');
    el.groupSphereMenuButton = $('groupSphereMenuButton');
    el.groupSphereMenu = $('groupSphereMenu');
    el.groupSphereEvening = $('groupSphereEvening');
    el.groupSphereStatus = $('groupSphereStatus');
    el.groupSphereFrame = $('groupSphereFrame');
    el.groupProfileRetry = $('groupProfileRetry');
    el.groupPointsRetry = $('groupPointsRetry');
    el.profilePointButton = $('profilePointButton');
    el.profilePointMenu = $('profilePointMenu');
    el.profilePointEdit = $('profilePointEdit');
    el.profilePointShow = $('profilePointShow');
    el.profilePointInfo = $('profilePointInfo');
    el.serviceControls = $('serviceControls');
    el.serviceSearch = $('serviceSearch');
    el.serviceSearchToggle = $('serviceSearchToggle');
    el.serviceOfferToggle = $('serviceOfferToggle');
    el.serviceOfferBody = $('serviceOfferBody');
    el.serviceGraphLink = $('serviceGraphLink');
    el.serviceSearchInput = $('serviceSearchInput');
    el.serviceSearchClear = $('serviceSearchClear');
    el.serviceSearchStatus = $('serviceSearchStatus');
    el.serviceSearchResults = $('serviceSearchResults');
    el.serviceControlsBody = $('serviceControlsBody');
    el.serviceControlsToggle = $('serviceControlsToggle');
    el.serviceSetPoint = $('serviceSetPoint');
    el.serviceCandidatePin = $('serviceCandidatePin');
    el.serviceSelectedInfo = $('serviceSelectedInfo');
    el.serviceOwnPointInfo = $('serviceOwnPointInfo');
    el.serviceParticipantNotice = $('serviceParticipantNotice');
    el.serviceNoticeClose = $('serviceNoticeClose');
    ['pointermove', 'wheel', 'keydown'].forEach(function (eventName) {
      el.map.addEventListener(eventName, function (event) {
        var picker = state.mapPointPicker;
        if (!picker || picker.busy || (eventName === 'pointermove' && !event.buttons) ||
            (eventName === 'keydown' && !/^(ArrowLeft|ArrowRight|ArrowUp|ArrowDown|\+|-)$/.test(event.key))) return;
        picker.gesture = true;
      });
    });
    el.mapMenuButton.addEventListener('click', function () {
      if (state.mapPointPicker) return;
      var expanded;
      if (state.groupChatId) {
        el.profilePointButton.click();
        expanded = state.profilePointMenuOpen;
      } else if (state.serviceMode) {
        el.serviceControls.hidden = !el.serviceControls.hidden;
        expanded = !el.serviceControls.hidden;
        if (expanded) {
          var firstControl = state.serviceParticipantsMode ? el.serviceControlsToggle : el.serviceOfferToggle;
          if (firstControl && !firstControl.hidden) firstControl.focus();
        }
      } else {
        state.rentalMapMenuOpen = !state.rentalMapMenuOpen;
        el.filterForm.hidden = !state.rentalMapMenuOpen;
        el.listPane.hidden = !state.rentalMapMenuOpen;
        expanded = state.rentalMapMenuOpen;
        if (expanded) $('filterQuery').focus();
        if (state.mapViewportResize) state.mapViewportResize();
      }
      el.mapMenuButton.setAttribute('aria-controls', state.groupChatId ? 'profilePointMenu' : state.serviceMode ? 'serviceControls' : 'filterForm listPane');
      el.mapMenuButton.setAttribute('aria-expanded', expanded ? 'true' : 'false');
      el.mapMenuButton.setAttribute('aria-label', expanded ? 'Закрыть меню карты' : 'Открыть меню карты');
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && state.mapPointPicker) {
        closeMapPointPicker(true);
        return;
      }
      if (event.key !== 'Escape' || state.serviceMode || !state.rentalMapMenuOpen) return;
      state.rentalMapMenuOpen = false;
      el.filterForm.hidden = true;
      el.listPane.hidden = true;
      el.mapMenuButton.setAttribute('aria-expanded', 'false');
      el.mapMenuButton.setAttribute('aria-label', 'Открыть меню карты');
      el.mapMenuButton.focus();
      if (state.mapViewportResize) state.mapViewportResize();
    });
    el.serviceControls.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') {
        el.serviceControls.hidden = true;
        el.mapMenuButton.setAttribute('aria-expanded', 'false');
        el.mapMenuButton.setAttribute('aria-label', 'Открыть меню карты');
        el.mapMenuButton.focus();
      }
    });
    $('serviceShareMap').addEventListener('click', async function () {
      try {
        await window.navigator.clipboard.writeText(state.serviceMode ? shareServiceUrl() : shareRentalUrl());
        setMapStatus('Ссылка на карту скопирована.');
      } catch (error) {
        setMapError('Не удалось скопировать ссылку на карту.');
      }
    });
    bindProfilePointControls();
    el.serviceControls.hidden = true;
    el.serviceControlsBody.hidden = !state.servicePanelExpanded;
    el.serviceOfferBody.hidden = true;
    el.serviceOfferToggle.setAttribute('aria-expanded', 'false');
    el.serviceSearch.hidden = true;
    el.serviceSearchToggle.hidden = true;
    el.serviceGraphLink.hidden = true;
    setText(el.serviceControlsToggle, 'Моё место');
    el.serviceControlsToggle.setAttribute('aria-expanded', state.servicePanelExpanded ? 'true' : 'false');
    el.serviceControlsToggle.addEventListener('click', function () {
      state.servicePanelExpanded = !state.servicePanelExpanded;
      bindProfilePointControls();
    el.serviceControlsBody.hidden = !state.servicePanelExpanded;
      el.serviceControlsToggle.setAttribute('aria-expanded', state.servicePanelExpanded ? 'true' : 'false');
    });
    el.serviceOfferToggle.addEventListener('click', function () {
      el.serviceOfferBody.hidden = !el.serviceOfferBody.hidden;
      el.serviceOfferToggle.setAttribute('aria-expanded', el.serviceOfferBody.hidden ? 'false' : 'true');
    });

    if (datingParam === '1' || /^dating_[\w-]+$/.test(datingParam || '')) {
      await initGroupMode('', false, datingParam);
      return;
    }
    var groupChatId = new URLSearchParams(window.location.search).get('chat_id') || '';
    if (new URLSearchParams(window.location.search).get('group_card') === '1') {
      await initGroupMode('', true);
      return;
    }
    if (new URLSearchParams(window.location.search).get('participant_map') === '1' && !groupChatId) {
      await initGroupMode('');
      return;
    }
    if (/^-?\d{1,20}$/.test(groupChatId)) {
      await initGroupMode(groupChatId);
      return;
    }

    if (isTruthy(new URLSearchParams(window.location.search).get('service'))) {
      el.mapMenuButton.setAttribute('aria-controls', 'serviceControls');
      if (isTruthy(new URLSearchParams(window.location.search).get('participants'))) {
        await initServiceParticipantsMode();
        return;
      }
      await initServiceMode();
      return;
    }

    el.mapMenuButton.setAttribute('aria-controls', 'filterForm listPane');
    document.body.classList.add('rental-map-mode');
    el.filterForm.hidden = true;
    el.listPane.hidden = true;
    initFiltersFromUrl();
    initMap();
    initServiceViewport();
    bindEvents();
    state.auth = await window.check_auth(false);
    await loadBotData();
    try { await loadServiceProfile(); } catch (error) { setText(el.profilePointInfo, 'Не удалось загрузить личную точку.'); }
    await loadRentals();
  }

  window.addEventListener('DOMContentLoaded', init);
})();
