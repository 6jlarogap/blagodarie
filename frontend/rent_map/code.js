(function () {
  'use strict';

  var SEARCH_LIMIT = 50;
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
    profilePointEditing: false,
    profilePointChanged: false,
    servicePointEditing: false,
    serviceMarkers: [],
    serviceOwnMarker: null,
    profilePointMenuOpen: false,
    profileControlsBound: false,
    profileMapBound: false,
    mapViewportResize: null,
    rentalMapMenuOpen: false,
    serviceReady: false,
    serviceSavingPoint: false,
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
    serviceParticipantWriting: false,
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

  function setMapStatus(message) {
    setText(el.mapStatus, message || '');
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
      setMapStatus('Карта недоступна, список точек открыт ниже.');
      return;
    }
    state.map = window.L.map(el.map, {
      zoomControl: true,
      scrollWheelZoom: true,
      doubleClickZoom: !state.serviceMode
    }).setView(MOSCOW, 10);
    if (state.map.attributionControl) state.map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
    window.L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap'
    }).addTo(state.map);
  }

  function clearMarkers() {
    Object.keys(state.markers).forEach(function (uuid) {
      if (state.map) state.map.removeLayer(state.markers[uuid]);
    });
    state.markers = {};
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
    setMapStatus('');
    renderLoading();
    updateUrlState();
    try {
      var results = await Promise.all([
        apiGet('/api/rental/search/', searchParams()),
        apiGet('/api/user/points/', pointParams())
      ]);
      var search = results[0];
      var points = results[1];
      if (!search.ok) throw new Error(responseMessage(search, 'Не удалось загрузить объявления'));
      if (!points.ok) throw new Error(responseMessage(points, 'Не удалось загрузить точки на карте'));

      state.offers = await ensureSelectedOffer((search.data && search.data.offers) || []);
      state.points = (points.data && points.data.points) || [];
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
      setMessage(error && error.message ? error.message : 'Не удалось загрузить прокат.', true);
      setMapStatus('Ошибка загрузки карты проката.');
      renderListings([]);
      renderMap([], MOSCOW);
    } finally {
      setLoading(false);
    }
  }

  async function loadBotData() {
    var response = await apiGet('/api/get_bot_data/', {});
    if (response.ok && response.data && response.data.username) {
      state.botUsername = response.data.username;
      el.botLink.href = 'https://t.me/' + encodeURIComponent(state.botUsername);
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
        setMapStatus(response && response.data && response.data.detail ||
          'Не удалось отправить предложение. Попробуйте ещё раз.');
      } catch (_error) {
        setMapStatus('Не удалось отправить предложение. Попробуйте ещё раз.');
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

  async function loadServiceProfile() {
    if (!state.auth || !state.auth.auth_token || !state.auth.user_uuid) return false;
    var response = await serviceAuthRequest('/api/profile', { params: { uuid: state.auth.user_uuid } });
    var profile = response.data && (response.data.profile || response.data);
    if (!response.ok) {
      if (response.status === 401 || response.status === 403) {
        state.serviceWriteDenied = true;
        el.serviceSetPoint.hidden = el.serviceSetPoint.disabled = true;
        el.serviceCancelPoint.hidden = el.serviceCancelPoint.disabled = true;
        el.serviceRemovePoint.hidden = el.serviceRemovePoint.disabled = true;
        el.serviceCandidatePin.hidden = true;
        el.serviceHelp.hidden = true;
      }
      return false;
    }
    if (!profile) return false;
    state.serviceOwnPoint = serviceCoordinates(profile) ? profile : null;
    renderServiceOwnPoint();
    setText(el.profilePointInfo, state.serviceOwnPoint ? 'Сохранённая личная точка.' : 'Личная точка не указана.');
    el.profilePointControl.hidden = false;
    el.profilePointEdit.textContent = state.groupChatId ? 'Указать мою точку' : state.serviceOwnPoint ? 'Изменить мою точку' : 'Указать мою точку';
    return true;
  }

  async function saveProfilePoint() {
    if (!state.profilePointEditing || !state.map || state.serviceSavingPoint) return;
    var center = state.map.getCenter();
    var point = { latitude: Number(center.lat), longitude: Number(center.lng) };
    if (!Number.isFinite(point.latitude) || !Number.isFinite(point.longitude) ||
        point.latitude < -90 || point.latitude > 90) return;
    point.longitude = ((point.longitude + 180) % 360 + 360) % 360 - 180;
    state.serviceSavingPoint = true;
    el.profilePointSave.disabled = true;
    el.profilePointCancel.disabled = true;
    el.profilePointButton.disabled = true;
    try {
      var response = await serviceAuthRequest('/api/profile', { method: 'PUT', json: Object.assign({ uuid: state.auth.user_uuid }, point) });
      if (!response.ok) throw new Error('save failed');
      state.serviceOwnPoint = point;
      state.profilePointEditing = false;
      state.profilePointChanged = false;
      el.serviceCandidatePin.hidden = true;
      renderServiceOwnPoint();
      if (state.serviceParticipantRoster) updateParticipantControls(state.serviceParticipantRoster);
      el.profilePointSave.hidden = true;
      el.profilePointCancel.hidden = true;
      el.profilePointEdit.hidden = false;
      el.profilePointHint.hidden = true;
      el.profilePointEdit.textContent = state.groupChatId ? 'Указать мою точку' : 'Изменить мою точку';
      setText(el.profilePointInfo, 'Личная точка сохранена.');
      if (state.groupChatId) await loadGroupPoints(false);
    } catch (error) {
      setText(el.profilePointInfo, 'Не удалось сохранить. Повторите попытку.');
    } finally {
      state.serviceSavingPoint = false;
      el.profilePointSave.disabled = false;
      el.profilePointCancel.disabled = false;
      el.profilePointButton.disabled = false;
    }
  }

  function cancelProfilePointEdit() {
    if (state.serviceSavingPoint || !state.profilePointEditing) return;
    state.profilePointEditing = false;
    state.profilePointChanged = false;
    el.serviceCandidatePin.hidden = true;
    el.profilePointSave.hidden = true;
    el.profilePointCancel.hidden = true;
    el.profilePointEdit.hidden = false;
    el.profilePointHint.hidden = true;
    el.profilePointEdit.textContent = state.groupChatId ? 'Указать мою точку' : state.serviceOwnPoint ? 'Изменить мою точку' : 'Указать мою точку';
    setText(el.profilePointInfo, state.serviceOwnPoint ? 'Изменение отменено.' : 'Личная точка не указана.');
    if (state.serviceParticipantRoster) updateParticipantControls(state.serviceParticipantRoster);
  }

  function bindProfilePointControls() {
    if (state.profileControlsBound) return;
    state.profileControlsBound = true;
    el.profilePointButton.addEventListener('click', function () {
      if (state.serviceSavingPoint) return;
      if (state.profilePointMenuOpen) {
        cancelProfilePointEdit();
        state.profilePointMenuOpen = false;
        el.profilePointMenu.hidden = true;
        el.profilePointButton.setAttribute('aria-expanded', 'false');
        (state.groupChatId ? el.mapMenuButton : el.profilePointButton).focus();
        return;
      }
      if (state.serviceOwnPoint && state.map && !state.groupEveningVisible) {
        var zoom = state.map.getZoom();
        state.map.setView(serviceCoordinates(state.serviceOwnPoint), zoom);
      }
      state.profilePointMenuOpen = true;
      el.profilePointMenu.hidden = false;
      el.profilePointButton.setAttribute('aria-expanded', 'true');
      (state.groupChatId && el.profilePointEdit.hidden ?
        (el.groupProfileRetry.hidden ? el.groupGraphLink : el.groupProfileRetry) : el.profilePointEdit).focus();
    });
    el.profilePointEdit.addEventListener('click', function () {
      if (!state.map || !state.auth || !state.auth.auth_token || state.servicePointEditing) return;
      if (state.cancelEveningEdit) state.cancelEveningEdit();
      state.profilePointEditing = true;
      state.profilePointChanged = false;
      el.profilePointEdit.hidden = true;
      el.profilePointSave.hidden = false;
      el.profilePointSave.disabled = false;
      el.profilePointCancel.hidden = false;
      el.profilePointHint.hidden = false;
      el.serviceCandidatePin.hidden = false;
      if (state.serviceParticipantRoster) updateParticipantControls(state.serviceParticipantRoster);
      setText(el.profilePointInfo, 'Передвиньте карту, чтобы выбрать личную точку.');
    });
    el.profilePointMenu.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !state.serviceSavingPoint) {
        cancelProfilePointEdit();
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
    el.profilePointSave.addEventListener('click', saveProfilePoint);
    el.profilePointCancel.addEventListener('click', cancelProfilePointEdit);
  }

  function markProfilePointChanged() {
    if (!state.profilePointEditing) return;
    state.profilePointChanged = true;
    el.profilePointSave.disabled = false;
  }

  function bindProfilePointMap() {
    if (!state.map || state.profileMapBound) return;
    state.profileMapBound = true;
    state.map.on('moveend', markProfilePointChanged);
  }

  function renderServiceOwnPoint() {
    if (state.serviceOwnMarker && state.map) state.map.removeLayer(state.serviceOwnMarker);
    state.serviceOwnMarker = null;
    if (state.groupEveningVisible) return;
    var coords = serviceCoordinates(state.serviceOwnPoint);
    if (!coords || !state.map) return;
    var duplicateMeeting = state.serviceParticipantsMode && state.serviceParticipantRoster &&
      (state.serviceParticipantRoster.participants || []).some(function (node) {
        return node.is_viewer && serviceCoordinates(node.meeting_point) &&
          serviceCoordinates(node.meeting_point).join(',') === coords.join(',');
      });
    if (duplicateMeeting) return;
    state.serviceOwnMarker = window.L.marker(coords, {
      icon: window.L.divIcon({ className: 'service-own-point', html: 'вы', iconSize: [20, 20], iconAnchor: [10, 10] }),
      title: 'Ваша точка'
    }).addTo(state.map);
    state.serviceOwnMarker.bindPopup('Ваша точка');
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

  function participantMarkerIcon(node, genderClass, isOwnMeeting) {
    var avatar = document.createElement('div');
    avatar.className = 'service-participant-avatar';
    var image = document.createElement('img');
    image.alt = '';
    var fallback = document.createElement('span');
    fallback.className = 'service-participant-fallback';
    fallback.textContent = (node.first_name || '?').slice(0, 1);
    avatar.appendChild(image);
    avatar.appendChild(fallback);
    fallback.hidden = false;
    if (node.photo) {
      image.src = node.photo;
      image.hidden = false;
      fallback.hidden = true;
      image.addEventListener('error', function () {
        image.hidden = true;
        fallback.hidden = false;
      });
    } else {
      image.hidden = true;
    }
    return window.L.divIcon({ className: 'service-participant-point ' + genderClass + (isOwnMeeting ? ' is-viewer-own' : ''),
      html: isOwnMeeting ? 'вы' : avatar, iconSize: [30, 30], iconAnchor: [15, 15] });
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
    var canWrite = writable && !state.profilePointEditing && Boolean(state.map && state.auth && state.auth.auth_token);
    var editing = state.servicePointEditing;
    el.serviceSetPoint.hidden = !canWrite;
    el.serviceSetPoint.disabled = !canWrite || state.serviceParticipantWriting;
    setText(el.serviceSetPoint, editing ? 'Сохранить место встречи' : roster.viewer_has_point ? 'Изменить место встречи' : 'Указать место встречи');
    el.serviceCancelPoint.hidden = !canWrite || !editing;
    el.serviceCancelPoint.disabled = !canWrite || state.serviceParticipantWriting;
    el.serviceRemovePoint.hidden = !canWrite || !roster.viewer_has_point || editing;
    el.serviceRemovePoint.disabled = !canWrite || state.serviceParticipantWriting;
    el.serviceCandidatePin.hidden = !state.profilePointEditing && (!canWrite || !editing);
    el.serviceHelp.hidden = !canWrite || !editing;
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
    state.servicePointEditing = false;
    state.serviceParticipantRoster = null;
    clearParticipantSearch(true);
    if (state.map && state.map.closePopup) state.map.closePopup();
    clearParticipantMarkers(true);
    el.serviceParticipantNotice.hidden = true;
    el.serviceHelp.hidden = true;
    el.serviceSetPoint.disabled = true;
    el.serviceSetPoint.hidden = true;
    el.serviceCancelPoint.disabled = true;
    el.serviceCancelPoint.hidden = true;
    el.serviceCandidatePin.hidden = true;
    el.serviceRemovePoint.disabled = true;
    el.serviceRemovePoint.hidden = true;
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
      el.serviceCancelPoint.hidden = true;
      el.serviceCancelPoint.disabled = true;
      el.serviceCandidatePin.hidden = true;
      el.serviceRemovePoint.hidden = true;
      el.serviceRemovePoint.disabled = true;
      throw new Error(responseMessage(response, 'Не удалось загрузить участников предложения.'));
    }
    var hasParticipants = Array.isArray(response.data.participants) && response.data.participants.length > 0;
    clearParticipantSearch(!hasParticipants);
    state.serviceDenied = false;
    state.serviceParticipantRoster = response.data;
    if (state.serviceOfferSid && Array.isArray(response.data.participants)) {
      el.serviceGraphLink.href = 'https://d3.doverabot.ru/?service_offer_sid=' + encodeURIComponent(state.serviceOfferSid);
      el.serviceGraphLink.hidden = false;
    } else {
      el.serviceGraphLink.hidden = true;
    }
    updateParticipantControls(response.data);
    renderParticipantRoster(response.data);
    if (hasParticipants) renderParticipantSearchResults();
    if (!state.serviceHasViewport && state.map) {
      var offerCoords = serviceCoordinates(response.data.offer);
      var viewer = (response.data.participants || []).find(function (node) { return node.is_viewer; });
      var ownCoords = viewer && serviceCoordinates(viewer.meeting_point);
      if (offerCoords && ownCoords) {
        state.map.fitBounds([offerCoords, ownCoords], { padding: [36, 36], maxZoom: 14 });
        state.serviceHasViewport = true;
        updateServiceUrl();
      } else if (offerCoords && !state.serviceHasViewport) {
        state.map.setView(offerCoords, Math.max(12, state.map.getZoom()));
        state.serviceHasViewport = true;
        updateServiceUrl();
      }
    }
    return response.data;
  }

  async function writeParticipantPoint(remove, chosenPoint) {
    if (!state.map || state.profilePointEditing || state.serviceParticipantWriting || state.serviceDenied || !state.auth ||
        !state.auth.auth_token || !state.serviceParticipantRoster ||
        (remove ? !state.serviceParticipantRoster.viewer_has_point || state.servicePointEditing : !state.servicePointEditing)) return;
    var point;
    if (!remove) {
      var center = chosenPoint || state.map.getCenter();
      point = { latitude: Number(center.lat), longitude: Number(center.lng) };
      if (!Number.isFinite(point.latitude) || !Number.isFinite(point.longitude) ||
          point.latitude < -90 || point.latitude > 90) return;
      point.longitude = ((point.longitude + 180) % 360 + 360) % 360 - 180;
    }
    state.serviceParticipantWriting = true;
    var acknowledged = false;
    var lastRoster = state.serviceParticipantRoster;
    function restoreRoster(roster) {
      if (!roster || state.serviceDenied) return;
      state.serviceParticipantRoster = roster;
      if (state.serviceOfferSid && Array.isArray(roster.participants)) {
        el.serviceGraphLink.href = 'https://d3.doverabot.ru/?service_offer_sid=' + encodeURIComponent(state.serviceOfferSid);
        el.serviceGraphLink.hidden = false;
      }
      updateParticipantControls(roster);
      var visibleRoster = roster;
      if (!roster.viewer_is_executor && !roster.viewer_has_point) {
        visibleRoster = Object.assign({}, roster, { participants: roster.participants.map(function (node) {
          var participant = Object.assign({}, node);
          delete participant.meeting_point;
          return participant;
        }) });
      }
      renderParticipantRoster(visibleRoster);
    }
    updateParticipantControls(state.serviceParticipantRoster);
    try {
      var before = await loadServiceParticipants();
      if (!before || !participantCanWrite(before) || state.serviceDenied) return;
      lastRoster = before;
      var response = await serviceAuthRequest('/api/service/participant-point', {
        method: remove ? 'DELETE' : 'PUT',
        json: remove ? { offer_sid: state.serviceOfferSid } : Object.assign({ offer_sid: state.serviceOfferSid }, point)
      });
      if (state.serviceDenied) return;
      if (response.status === 401 || response.status === 403) {
        clearParticipantData('Нет доступа к участникам этого предложения.');
        return;
      }
      if (!response.ok) throw new Error('write failed');
      acknowledged = true;
      state.serviceRequestId += 1;
      if (remove) {
        var viewer = lastRoster.participants.find(function (node) { return node.is_viewer; });
        if (viewer) delete viewer.meeting_point;
        lastRoster.viewer_has_point = false;
      } else {
        var viewer = lastRoster.participants.find(function (node) { return node.is_viewer; });
        if (viewer) viewer.meeting_point = point;
        lastRoster.viewer_has_point = true;
      }
      state.servicePointEditing = false;
      restoreRoster(lastRoster);
      setMapStatus(remove ? 'Ваша точка удалена.' : 'Точка сохранена');
      try {
        await loadServiceParticipants();
      } catch (refreshError) {
        if (!state.serviceDenied) {
          restoreRoster(lastRoster);
          setMapStatus(remove ? 'Точка удалена, но не удалось обновить участников.' :
            'Точка сохранена, но не удалось обновить участников.');
        }
      }
    } catch (error) {
      if (!state.serviceDenied && !state.serviceParticipantRoster) restoreRoster(lastRoster);
      if (!state.serviceDenied) setMapStatus(acknowledged ?
        'Точка сохранена, но не удалось обновить участников.' :
        (remove ? 'Не удалось убрать точку. Повторите попытку.' :
          'Не удалось сохранить точку. Повторите попытку.'));
    } finally {
      state.serviceParticipantWriting = false;
      if (state.serviceParticipantRoster && !state.serviceDenied) updateParticipantControls(state.serviceParticipantRoster);
    }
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
    setText(el.serviceHelp, 'Передвиньте карту под пином и сохраните место встречи.');
    setText($('serviceParticipantNoticeText'), 'Чтобы увидеть точки участников, укажите удобное место встречи или отправления: двигайте карту под пином и нажмите «Сохранить точку». Точку увидят исполнитель и подтверждённые участники этого предложения.');
    el.serviceSearchToggle.hidden = false;
    setText(el.serviceSearchToggle, 'Поиск участников');
    el.serviceSearchToggle.setAttribute('aria-label', 'Поиск участников');
    el.serviceSearchToggle.setAttribute('aria-expanded', 'false');
    el.serviceHelp.hidden = true;
    el.serviceSetPoint.hidden = true;
    el.serviceCandidatePin.hidden = true;
    el.serviceCancelPoint.hidden = true;
    el.serviceRemovePoint.hidden = true;
    el.serviceParticipantNotice.hidden = true;
    state.serviceOfferSid = new URLSearchParams(window.location.search).get('offer_sid') || '';
    state.auth = await window.check_auth(false);
    state.map = window.L ? window.L.map(el.map, { zoomControl: true, scrollWheelZoom: true,
      doubleClickZoom: true }).setView(MOSCOW, 10) : null;
    if (state.map && state.map.attributionControl) state.map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
    initServiceViewport();
    if (state.map) bindProfilePointMap();
    if (!state.map) {
      el.map.className = 'fallback-map';
      setMapStatus('Карта недоступна. Точки нельзя показать или изменить.');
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
      if (state.serviceParticipantWriting || state.serviceDenied || !state.serviceParticipantRoster ||
          !participantCanWrite(state.serviceParticipantRoster) || !state.auth || !state.auth.auth_token) return;
      if (!state.servicePointEditing) {
        state.servicePointEditing = true;
        updateParticipantControls(state.serviceParticipantRoster);
        return;
      }
      return writeParticipantPoint(false);
    });
    el.serviceCancelPoint.addEventListener('click', function () {
      if (state.serviceParticipantWriting || !state.servicePointEditing || !state.serviceParticipantRoster) return;
      state.servicePointEditing = false;
      updateParticipantControls(state.serviceParticipantRoster);
      setMapStatus(state.serviceParticipantRoster.viewer_has_point ? 'Изменение отменено.' : 'Выбор точки отменён.');
    });
    el.serviceRemovePoint.addEventListener('click', function () {
      if (state.serviceParticipantWriting || state.servicePointEditing) return;
      return writeParticipantPoint(true);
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
    state.map.on('moveend', function () { markProfilePointChanged(); updateServiceUrl(); });
    window.addEventListener('focus', function () {
      return loadServiceParticipants().catch(function (error) { setMapStatus(error.message); });
    });
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'visible') {
        return loadServiceParticipants().catch(function (error) { setMapStatus(error.message); });
      }
    });
    try {
      await loadServiceParticipants();
    } catch (error) {
      setMapStatus(error.message || 'Не удалось загрузить участников предложения.');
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
        el.serviceCandidatePin.hidden = true;
        el.serviceCancelPoint.hidden = true;
        el.serviceRemovePoint.hidden = true;
        el.serviceHelp.hidden = true;
        state.servicePointEditing = false;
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

  async function saveServicePoint(latitude, longitude, remove) {
    if (!state.map || state.serviceSavingPoint || state.profilePointEditing || state.serviceWriteDenied || !state.auth || !state.auth.auth_token ||
        !state.auth.user_uuid || (remove ? !state.serviceOwnPoint || state.servicePointEditing : !state.servicePointEditing)) return;
    var point = remove ? { latitude: null, longitude: null } : { latitude: Number(latitude), longitude: Number(longitude) };
    if (!remove && (!Number.isFinite(point.latitude) || !Number.isFinite(point.longitude) ||
        point.latitude < -90 || point.latitude > 90)) return;
    if (!remove) point.longitude = ((point.longitude + 180) % 360 + 360) % 360 - 180;
    state.serviceSavingPoint = true;
    el.serviceSetPoint.disabled = true;
    el.serviceCancelPoint.disabled = true;
    el.serviceRemovePoint.disabled = true;
    var response;
    try {
      response = await serviceAuthRequest('/api/profile', {
        method: 'PUT',
        json: Object.assign({ uuid: state.auth.user_uuid }, point)
      });
      if (!response.ok) throw new Error('save failed');
      state.serviceOwnPoint = remove ? null : point;
      state.servicePointEditing = false;
      renderServiceOwnPoint();
      el.serviceCandidatePin.hidden = !state.servicePointEditing;
      el.serviceSetPoint.hidden = false;
      setText(el.serviceSetPoint, state.serviceOwnPoint ? 'Изменить точку' : 'Указать точку');
      el.serviceCancelPoint.hidden = true;
      el.serviceRemovePoint.hidden = !state.serviceOwnPoint;
      el.serviceHelp.hidden = !state.servicePointEditing;
      setText(el.serviceOwnPointInfo, state.serviceOwnPoint ? 'Точка сохранена' : 'Ваша точка ещё не указана.');
      setMapStatus(remove ? 'Ваша точка удалена.' : 'Точка сохранена');
      updateServiceUrl();
    } catch (error) {
      if (response && (response.status === 401 || response.status === 403)) {
        state.serviceWriteDenied = true;
        el.serviceSetPoint.hidden = true;
        el.serviceCandidatePin.hidden = true;
        el.serviceCancelPoint.hidden = true;
        el.serviceRemovePoint.hidden = true;
        el.serviceHelp.hidden = true;
        setMapStatus('Нет доступа для сохранения точки.');
      } else {
        setMapStatus('Не удалось сохранить точку. Повторите попытку.');
      }
    } finally {
      state.serviceSavingPoint = false;
      el.serviceSetPoint.disabled = state.serviceWriteDenied || !state.map;
      el.serviceCancelPoint.disabled = state.serviceWriteDenied || !state.map;
      el.serviceRemovePoint.disabled = state.serviceWriteDenied || !state.map;
    }
  }

  async function loadGroupPoints(fit) {
    var requestId = state.groupRequestId = (state.groupRequestId || 0) + 1;
    var controller = new AbortController();
    var timer;
    var active = true;
    setMapStatus('');
    el.groupLoadProgress.hidden = false;
    el.groupLoadProgress.textContent = 'Загрузка карты: ожидание данных…';
    try {
      var authenticated = state.auth && state.auth.auth_token && state.auth.user_uuid;
      var response = await Promise.race([serviceAuthRequest(authenticated ? '/api/group/map/' : '/api/user/points/', {
        params: { chat_id: state.groupChatId },
        signal: controller.signal,
        onProgress: function (progress) {
          if (!active || requestId !== state.groupRequestId || state.groupOffersVisible || state.groupEveningVisible) return;
          el.groupLoadProgress.textContent = 'Загрузка карты: получено ' + progress.received +
            (progress.total ? ' из ' + progress.total : '') + ' байт';
        }
      }), new Promise(function (_, reject) { timer = window.setTimeout(function () { controller.abort(); reject(new Error('timeout')); }, 30000); })]);
      if (requestId !== state.groupRequestId) return false;
      if (!response.ok || !response.data || !Array.isArray(authenticated ? response.data.nodes : response.data.points)) throw new Error('load failed');
      var points = (authenticated ? response.data.nodes : response.data.points).filter(serviceCoordinates);
      if (authenticated) {
        var pointIds = new Set(points.map(function (point) { return String(point.id); }));
        state.groupData = Object.assign({}, response.data, { nodes: points, links: (response.data.links || []).filter(function (link) {
          return pointIds.has(String(link.source)) && pointIds.has(String(link.target));
        }) });
        if (state.groupSphereReady) el.groupSphereFrame.contentWindow.postMessage({ type: 'group-graph-data', data: state.groupData }, window.location.origin);
      }
      clearMarkers();
      var bounds = [];
      points.forEach(function (point, index) {
        var coords = serviceCoordinates(point);
        if (!coords || !state.map) return;
        var marker = window.L.marker(coords, { title: point.title || point.first_name || 'Участник', icon: participantMarkerIcon({ first_name: point.title || point.first_name, photo: point.icon || point.photo }, '', false) }).addTo(state.map);
        if (point.popup) marker.bindPopup(point.popup);
        state.markers[index] = marker;
        bounds.push(coords);
      });
      if (authenticated && Array.isArray(response.data.links)) {
        var byId = new Map(points.map(function (point) { return [String(point.id), serviceCoordinates(point)]; }));
        response.data.links.forEach(function (link, index) {
          var from = byId.get(String(link.source)), to = byId.get(String(link.target));
          if (link.attitude !== 't' || !from || !to || from.join(',') === to.join(',')) return;
          var line = window.L.polyline([from, to], { color: '#35805b', weight: 2, opacity: 0.7 }).addTo(state.map);
          state.markers['link-' + index] = line;
          var angle = Math.atan2(to[1] - from[1], to[0] - from[0]) * 180 / Math.PI;
          var arrow = window.L.marker([from[0] + (to[0] - from[0]) * 0.65, from[1] + (to[1] - from[1]) * 0.65], {
            interactive: false, icon: window.L.divIcon({ className: '', html: '<span style="display:block;color:#35805b;transform:rotate(' + angle + 'deg)">▲</span>', iconSize: [16, 16], iconAnchor: [8, 8] })
          }).addTo(state.map);
          state.markers['arrow-' + index] = arrow;
        });
      }
      if (state.groupOffersVisible || state.groupEveningVisible) Object.keys(state.markers).forEach(function (key) { state.map.removeLayer(state.markers[key]); });
      if (fit && !state.groupOffersVisible && !state.groupEveningVisible && !state.groupMapInteracted && !state.profilePointEditing && state.map && bounds.length > 1) state.map.fitBounds(bounds, { padding: [36, 36], maxZoom: 14 });
      else if (fit && !state.groupOffersVisible && !state.groupEveningVisible && !state.groupMapInteracted && !state.profilePointEditing && state.map && bounds.length === 1) state.map.setView(bounds[0], 12);
      if (!state.groupOffersVisible && !state.groupEveningVisible) setMapStatus(bounds.length ? '' : 'В группе пока нет точек на карте.');
      return true;
    } catch (error) {
      if (requestId === state.groupRequestId && !state.groupOffersVisible && !state.groupEveningVisible) setMapStatus('Не удалось обновить точки группы. Откройте карту повторно.');
      return false;
    } finally {
      active = false;
      window.clearTimeout(timer);
      if (requestId === state.groupRequestId) el.groupLoadProgress.hidden = true;
    }
  }

  async function initGroupMode(chatId) {
    state.groupChatId = chatId;
    state.serviceMode = true;
    document.body.classList.add('service-mode', 'group-map-mode');
    $('pageTitle').textContent = 'Карта группы';
    el.mapMenuButton.setAttribute('aria-controls', 'profilePointMenu');
    initMap();
    initServiceViewport();
    bindProfilePointMap();
    ['pointerdown', 'wheel', 'keydown'].forEach(function (event) {
      el.map.addEventListener(event, function () { state.groupMapInteracted = true; }, { once: true });
    });
    setMapStatus('');
    el.groupLoadProgress.hidden = false;
    el.groupLoadProgress.textContent = 'Авторизация в Telegram…';
    var authTimer, authTimedOut = false;
    var authPromise = Promise.race([window.check_auth(false), new Promise(function (_, reject) { authTimer = window.setTimeout(function () { authTimedOut = true; reject(new Error('timeout')); }, 30000); })]);
    el.profilePointControl.hidden = false;
    el.profilePointEdit.hidden = true;
    el.groupGraphLink.href = (/(^|\.)doverabot\.ru$/i.test(window.location.hostname)
      ? 'https://d3.doverabot.ru/' : '/graph/') + '?tgr=' + encodeURIComponent(chatId);
    el.groupGraphLink.hidden = false;
    el.groupSphereCurrent.setAttribute('aria-current', 'true');
    el.groupPeople.hidden = false;
    el.groupOffers.hidden = false;
    el.groupEvening.hidden = false;
    var eveningActive = false, eveningEditing = false, eveningSaving = false;
    var eveningMarkers = [], eveningTimer, eveningRequest = 0, eveningOwn = false;
    function eveningControls() {
      el.eveningEdit.hidden = !eveningActive || eveningEditing || !state.auth || !state.auth.auth_token;
      el.eveningSave.hidden = !eveningActive || !eveningEditing;
      el.eveningCancel.hidden = !eveningActive || !eveningEditing;
      el.eveningRemove.hidden = !eveningActive || eveningEditing || !eveningOwn;
      el.eveningSave.disabled = el.eveningCancel.disabled = el.eveningRemove.disabled = eveningSaving;
      el.serviceCandidatePin.hidden = !eveningEditing && !state.profilePointEditing;
    }
    function leaveEvening() {
      var wasActive = eveningActive;
      eveningActive = false;
      state.groupEveningVisible = false;
      eveningEditing = false;
      eveningRequest++;
      window.clearTimeout(eveningTimer);
      eveningMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
      eveningMarkers = [];
      el.groupEvening.setAttribute('aria-pressed', 'false');
      eveningControls();
      if (wasActive) renderServiceOwnPoint();
    }
    function editEvening(coords) {
      if (!eveningActive || eveningSaving || !state.auth || !state.auth.auth_token) return;
      cancelProfilePointEdit();
      eveningEditing = true;
      if (!state.profilePointMenuOpen) el.profilePointButton.click();
      if (coords) state.map.setView(coords, state.map.getZoom());
      eveningControls();
      setMapStatus('Передвиньте карту под пином и сохраните место на вечер.');
    }
    async function loadEvening() {
      var request = ++eveningRequest;
      try {
        var response = await serviceAuthRequest('/api/group/evening/', { params: { chat_id: chatId } });
        if (request !== eveningRequest || !eveningActive) return;
        if (!response.ok || !response.data || !Array.isArray(response.data.points)) throw new Error('load failed');
        var serverNow = Date.parse(response.data.server_time);
        if (!Number.isFinite(serverNow)) throw new Error('invalid server time');
        var fetchedAt = Date.now();
        function renderEvening() {
          if (!eveningActive || request !== eveningRequest) return;
          eveningMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
          eveningMarkers = [];
          eveningOwn = false;
          var now = serverNow + Date.now() - fetchedAt, next = Infinity;
          response.data.points.forEach(function (point) {
            var coords = serviceCoordinates(point), expires = Date.parse(point.expires_at);
            if (!coords || !Number.isFinite(expires) || expires <= now) return;
            next = Math.min(next, expires - now);
            var own = point.is_self === true;
            if (own) eveningOwn = true;
            var popup = document.createElement('div');
            var title = document.createElement('p');
            title.textContent = point.label || point.name || 'Место на вечер';
            popup.appendChild(title);
            if (!own) {
              var choose = document.createElement('button');
              choose.type = 'button';
              choose.className = 'button secondary';
              choose.textContent = 'Пойду сюда';
              choose.addEventListener('click', function () { editEvening(coords); });
              popup.appendChild(choose);
            }
            eveningMarkers.push(window.L.marker(coords, { title: point.name || 'Место на вечер' }).addTo(state.map).bindPopup(popup));
          });
          eveningControls();
          if (!eveningEditing) setMapStatus(eveningMarkers.length ? '' : 'Пока никто не выбрал место на вечер.');
          if (Number.isFinite(next)) eveningTimer = window.setTimeout(renderEvening, Math.min(next + 1, 2147483647));
        }
        window.clearTimeout(eveningTimer);
        renderEvening();
      } catch (error) {
        if (request === eveningRequest && eveningActive) setMapStatus('Не удалось загрузить места на вечер. Откройте режим повторно.');
      }
    }
    el.groupEvening.addEventListener('click', function () {
      cancelProfilePointEdit();
      leaveEvening();
      closeGroupMenu();
      state.groupOfferWanted = false;
      state.groupOffersVisible = false;
      state.serviceMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
      state.serviceMarkers = [];
      Object.keys(state.markers).forEach(function (key) { state.map.removeLayer(state.markers[key]); });
      eveningActive = true;
      state.groupEveningVisible = true;
      renderServiceOwnPoint();
      el.groupPeople.setAttribute('aria-pressed', 'false');
      el.groupOffers.setAttribute('aria-pressed', 'false');
      el.groupEvening.setAttribute('aria-pressed', 'true');
      eveningControls();
      if (!state.auth || !state.auth.auth_token) { setMapStatus('Откройте карту из Telegram, чтобы увидеть места на вечер.'); return; }
      setMapStatus('Загрузка мест на вечер…');
      return loadEvening();
    });
    el.eveningEdit.addEventListener('click', function () { editEvening(); });
    state.cancelEveningEdit = function () {
      if (eveningEditing) { eveningEditing = false; eveningControls(); }
    };
    el.eveningCancel.addEventListener('click', function () { if (!eveningSaving) { eveningEditing = false; eveningControls(); setMapStatus('Выбор места отменён.'); } });
    async function writeEvening(remove) {
      if (eveningSaving || !eveningActive || !state.auth || !state.auth.auth_token || (!remove && !eveningEditing)) return;
      var center = state.map.getCenter();
      var point = { chat_id: chatId, latitude: Number(center.lat), longitude: Number(center.lng) };
      if (!remove && (!Number.isFinite(point.latitude) || !Number.isFinite(point.longitude) || point.latitude < -90 || point.latitude > 90)) return;
      point.longitude = ((point.longitude + 180) % 360 + 360) % 360 - 180;
      eveningSaving = true;
      eveningControls();
      try {
        var response = await serviceAuthRequest('/api/group/evening/', { method: remove ? 'DELETE' : 'PUT', json: remove ? { chat_id: chatId } : point });
        if (!response.ok) throw new Error('write failed');
        eveningEditing = false;
        if (eveningActive) await loadEvening();
      } catch (error) { if (eveningActive) setMapStatus('Не удалось сохранить место на вечер. Повторите попытку.'); }
      finally { eveningSaving = false; eveningControls(); }
    }
    el.eveningSave.addEventListener('click', function () { return writeEvening(false); });
    el.eveningRemove.addEventListener('click', function () { return writeEvening(true); });
    function closeGroupMenu() {
      state.profilePointMenuOpen = false;
      el.profilePointMenu.hidden = true;
      el.profilePointButton.setAttribute('aria-expanded', 'false');
      el.mapMenuButton.setAttribute('aria-expanded', 'false');
      el.mapMenuButton.setAttribute('aria-label', 'Открыть меню карты');
    }
    el.groupPeople.addEventListener('click', function () {
      var wasEvening = eveningActive;
      leaveEvening();
      closeGroupMenu();
      state.groupOfferWanted = false;
      if (state.groupOffersLoading) setMapStatus('');
      el.groupPeople.setAttribute('aria-pressed', 'true');
      el.groupOffers.setAttribute('aria-pressed', 'false');
      if (!state.groupOffersVisible && !wasEvening) return;
      state.groupOffersVisible = false;
      state.serviceMarkers.forEach(function (marker) { state.map.removeLayer(marker); });
      state.serviceMarkers = [];
      Object.keys(state.markers).forEach(function (key) { state.markers[key].addTo(state.map); });
      setMapStatus('');
    });
    el.groupOffers.addEventListener('click', async function () {
      var wasEvening = eveningActive;
      leaveEvening();
      if (wasEvening) Object.keys(state.markers).forEach(function (key) { state.markers[key].addTo(state.map); });
      closeGroupMenu();
      state.groupOfferWanted = true;
      if (state.groupOffersLoading || state.groupOffersVisible) return;
      state.groupOffersLoading = true;
      try {
        if (!state.groupOffers) {
          setMapStatus('Загрузка предложений…');
          var page = 0, offers = [];
          do {
            var response = await serviceAuthRequest('/api/service/map', { params: { group_chat_id: chatId, page: page } });
            if (!response.ok || !response.data) throw new Error('load failed');
            offers = offers.concat(response.data.offers || []);
            page = response.data.next_page;
          } while (page !== null && page !== undefined);
          loadBotData().then(function () {
            if (state.groupOffersVisible) renderServiceMarkers(state.groupOffers);
          }).catch(function () {});
          state.groupOffers = offers;
        }
        if (!state.groupOfferWanted) return;
        state.groupOffersVisible = true;
        el.groupPeople.setAttribute('aria-pressed', 'false');
        el.groupOffers.setAttribute('aria-pressed', 'true');
        Object.keys(state.markers).forEach(function (key) { state.map.removeLayer(state.markers[key]); });
        renderServiceMarkers(state.groupOffers);
        setMapStatus(state.groupOffers.length ? '' : 'У участников группы пока нет предложений на карте.');
      } catch (error) {
        if (state.groupOfferWanted) setMapStatus('Не удалось загрузить предложения. Повторите попытку.');
      } finally {
        state.groupOffersLoading = false;
      }
    });
    el.groupGraphLink.addEventListener('click', function (event) {
      if (!state.groupData) return;
      event.preventDefault();
      var wasEvening = eveningActive;
      leaveEvening();
      if (wasEvening) Object.keys(state.markers).forEach(function (key) { state.markers[key].addTo(state.map); });
      closeGroupMenu();
      state.groupOfferWanted = false;
      el.groupGraphLink.setAttribute('aria-current', 'true');
      el.groupPeople.setAttribute('aria-pressed', 'false');
      el.groupOffers.setAttribute('aria-pressed', 'false');
      if (!el.groupSphereFrame.getAttribute('src')) {
        setText(el.groupSphereStatus, 'Загрузка сферы…');
        el.groupSphereFrame.src = './group-sphere/?group_embed=1&tgr=' + encodeURIComponent(chatId);
        window.setTimeout(function () {
          if (!state.groupSphereReady) {
            el.groupSphereFrame.removeAttribute('src');
            setText(el.groupSphereStatus, 'Не удалось загрузить сферу. Вернитесь на карту и попробуйте снова.');
          }
        }, 15000);
      }
      el.groupSphere.hidden = false;
      el.groupSphereMenuButton.focus();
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
      el.groupPeople.click();
      el.groupGraphLink.focus();
      if (state.map) state.map.invalidateSize();
    });
    el.groupSphereCurrent.addEventListener('click', function () {
      el.groupSphereMenu.hidden = true;
      el.groupSphereMenuButton.setAttribute('aria-expanded', 'false');
    });
    el.groupSpherePoint.addEventListener('click', function () {
      el.groupSphereBack.click();
      if (!state.profilePointMenuOpen) el.profilePointButton.click();
      if (!state.profilePointEditing) el.profilePointEdit.click();
    });
    el.groupSphereOffers.addEventListener('click', function () {
      el.groupSphereBack.click();
      if (!state.groupOffersVisible) el.groupOffers.click();
    });
    el.groupSphereEvening.addEventListener('click', function () {
      el.groupSphereBack.click();
      el.groupEvening.click();
    });
    window.addEventListener('message', function (event) {
      if (event.origin !== window.location.origin || event.source !== el.groupSphereFrame.contentWindow || !event.data) return;
      if (event.data.type === 'group-graph-ready' && state.groupData) {
        state.groupSphereReady = true;
        setText(el.groupSphereStatus, '');
        el.groupSphereFrame.contentWindow.postMessage({ type: 'group-graph-data', data: state.groupData }, window.location.origin);
      } else if (event.data.type === 'group-graph-changed') {
        loadGroupPoints(false);
      }
    });
    async function loadProfile() {
      var loaded = false;
      try { loaded = await loadServiceProfile(); } catch (error) { /* Show retry below. */ }
      el.profilePointEdit.hidden = !loaded;
      el.groupProfileRetry.hidden = loaded;
      if (!loaded) setText(el.profilePointInfo, 'Не удалось загрузить личную точку. Повторите попытку.');
      return loaded;
    }
    el.groupProfileRetry.addEventListener('click', loadProfile);
    var telegram = window.Telegram && window.Telegram.WebApp;
    if (telegram && telegram.isVersionAtLeast && telegram.isVersionAtLeast('8.0') && telegram.requestFullscreen) {
      try { telegram.requestFullscreen(); } catch (error) { /* Expanded view remains available. */ }
    }
    var authFailed = false;
    try {
      state.auth = await authPromise;
    } catch (error) {
      state.auth = null;
      authFailed = true;
    } finally {
      window.clearTimeout(authTimer);
    }
    if (!state.map) { el.groupLoadProgress.hidden = true; setMapStatus('Карта недоступна. Откройте карту повторно.'); return; }
    var profilePromise = state.auth && state.auth.auth_token && state.auth.user_uuid ? loadProfile() : Promise.resolve(false);
    if (!state.auth || !state.auth.auth_token || !state.auth.user_uuid) {
      var authCode = authTimedOut ? (window.Telegram && window.Telegram.WebApp ? 'auth_timeout' : 'sdk_timeout') : authFailed ? 'unexpected_error' : window.telegram_web_app_auth_error;
      if (!/^(sdk_unavailable|sdk_timeout|init_data_missing|auth_network_error|auth_response_invalid|auth_http_[1-5][0-9]{2}|auth_timeout|unexpected_error)$/.test(authCode || '')) authCode = '';
      if (authTimedOut && typeof window.get_telegram_auth_stage === 'function') {
        var authStage = window.get_telegram_auth_stage();
        if (typeof authStage === 'string' && /^(sdk|request|body|redeem)$/.test(authStage)) authCode += '_' + authStage;
      }
      setText(el.profilePointInfo, authCode ? 'Не удалось войти (' + authCode + ').' : 'Откройте карту из Telegram, чтобы изменить личную точку.');
      if (typeof window.get_telegram_auth_diagnostics === 'function') {
        var diagnostics = document.createElement('pre');
        diagnostics.textContent = window.get_telegram_auth_diagnostics();
        diagnostics.style.whiteSpace = 'pre-wrap';
        diagnostics.style.overflowWrap = 'anywhere';
        el.profilePointInfo.appendChild(diagnostics);
        if (!state.profilePointMenuOpen) el.profilePointButton.click();
      }
    }
    var results = await Promise.all([profilePromise, loadGroupPoints(true)]);
    if (results[0] && !state.serviceOwnPoint && !state.profilePointEditing && !state.groupEveningVisible) {
      if (!state.profilePointMenuOpen) el.profilePointButton.click();
      el.profilePointEdit.click();
    }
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
    setText(el.serviceHelp, 'Двигайте карту под пином, затем нажмите «Сохранить точку».');
    el.serviceSetPoint.hidden = true;
    el.serviceCandidatePin.hidden = true;
    el.serviceCancelPoint.hidden = true;
    el.serviceRemovePoint.hidden = true;
    el.serviceHelp.hidden = true;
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
      el.serviceCancelPoint.hidden = true;
      el.serviceRemovePoint.hidden = true;
    }
    initServiceViewport();
    if (state.map) bindProfilePointMap();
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
        state.servicePointEditing = false;
        setText(el.serviceOwnPointInfo, state.serviceOwnPoint ? 'Точка сохранена' : 'Ваша точка ещё не указана.');
        el.serviceCandidatePin.hidden = !state.map || !state.servicePointEditing;
        el.serviceSetPoint.hidden = !state.map;
        setText(el.serviceSetPoint, state.serviceOwnPoint ? 'Изменить точку' : 'Указать точку');
        el.serviceSetPoint.disabled = !state.map;
        el.serviceCancelPoint.hidden = true;
        el.serviceRemovePoint.hidden = !state.map || !state.serviceOwnPoint;
        el.serviceHelp.hidden = !state.map || !state.servicePointEditing;
        if (!state.serviceHasViewport && !state.serviceOfferSid && state.map && state.serviceOwnPoint) {
          state.map.setView(serviceCoordinates(state.serviceOwnPoint), 12);
        }
      } else if (state.serviceWriteDenied) {
        state.serviceWriteDenied = true;
        el.serviceCandidatePin.hidden = true;
        el.serviceSetPoint.hidden = true;
        el.serviceSetPoint.disabled = true;
        el.serviceCancelPoint.hidden = true;
        el.serviceRemovePoint.hidden = true;
      }
    } else {
      setMapStatus('Авторизуйтесь через Telegram, чтобы просматривать и сохранять точки.');
      el.serviceSetPoint.disabled = true;
      el.serviceSetPoint.hidden = true;
      el.serviceCandidatePin.hidden = true;
      el.serviceCancelPoint.hidden = true;
      el.serviceRemovePoint.hidden = true;
    }
    el.serviceSetPoint.addEventListener('click', function () {
      if (state.serviceSavingPoint || state.profilePointEditing || state.serviceWriteDenied || !state.map || !state.auth || !state.auth.auth_token) return;
      if (!state.servicePointEditing) {
        state.servicePointEditing = true;
        el.serviceCandidatePin.hidden = false;
        el.serviceSetPoint.textContent = 'Сохранить точку';
        el.serviceCancelPoint.hidden = false;
        el.serviceRemovePoint.hidden = true;
        el.serviceHelp.hidden = false;
        setMapStatus('Выберите место и нажмите «Сохранить точку».');
        return;
      }
      var center = state.map ? state.map.getCenter() : { lat: state.serviceCenter[0], lng: state.serviceCenter[1] };
      return saveServicePoint(center.lat, center.lng);
    });
    el.serviceCancelPoint.addEventListener('click', function () {
      if (state.serviceSavingPoint || !state.servicePointEditing) return;
      state.servicePointEditing = false;
      el.serviceCandidatePin.hidden = true;
      el.serviceSetPoint.textContent = state.serviceOwnPoint ? 'Изменить точку' : 'Указать точку';
      el.serviceCancelPoint.hidden = true;
      el.serviceRemovePoint.hidden = !state.serviceOwnPoint;
      el.serviceHelp.hidden = true;
      setText(el.serviceOwnPointInfo, state.serviceOwnPoint ? 'Точка сохранена' : 'Ваша точка ещё не указана.');
      setMapStatus(state.serviceOwnPoint ? 'Изменение отменено.' : 'Выбор точки отменён.');
    });
    el.serviceRemovePoint.addEventListener('click', function () {
      if (state.serviceSavingPoint || state.servicePointEditing) return;
      return saveServicePoint(null, null, true);
    });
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
      setMapStatus(error.message || 'Не удалось загрузить карту предложений.');
    }
    if (state.map) {
      state.map.on('moveend', function () {
        markProfilePointChanged();
        if (!state.serviceReady || state.serviceViewportResizing) return;
        updateServiceUrl();
        return requestServiceOffers().catch(function (error) {
          setMapStatus(error.message || 'Не удалось загрузить карту предложений.');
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
        setMapStatus('Карта еще не готова.');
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
    el.filterForm = $('filterForm');
    el.map = $('map');
    el.mapStatus = $('mapStatus');
    el.listingList = $('listingList');
    el.listPane = $('listPane');
    el.resultCount = $('resultCount');
    el.stateMessage = $('stateMessage');
    el.botLink = $('botLink');
    el.sheetToggle = $('sheetToggle');

    el.mapMenuButton = $('mapMenuButton');
    el.profilePointControl = $('profilePointControl');
    el.groupGraphLink = $('groupGraphLink');
    el.groupLoadProgress = $('groupLoadProgress');
    el.groupOffers = $('groupOffers');
    el.groupEvening = $('groupEvening');
    el.eveningEdit = $('eveningEdit');
    el.eveningSave = $('eveningSave');
    el.eveningCancel = $('eveningCancel');
    el.eveningRemove = $('eveningRemove');
    el.groupPeople = $('groupPeople');
    el.groupSphere = $('groupSphere');
    el.groupSphereBack = $('groupSphereBack');
    el.groupSphereCurrent = $('groupSphereCurrent');
    el.groupSphereMenuButton = $('groupSphereMenuButton');
    el.groupSphereMenu = $('groupSphereMenu');
    el.groupSpherePoint = $('groupSpherePoint');
    el.groupSphereOffers = $('groupSphereOffers');
    el.groupSphereEvening = $('groupSphereEvening');
    el.groupSphereStatus = $('groupSphereStatus');
    el.groupSphereFrame = $('groupSphereFrame');
    el.groupProfileRetry = $('groupProfileRetry');
    el.profilePointButton = $('profilePointButton');
    el.profilePointMenu = $('profilePointMenu');
    el.profilePointEdit = $('profilePointEdit');
    el.profilePointSave = $('profilePointSave');
    el.profilePointCancel = $('profilePointCancel');
    el.profilePointInfo = $('profilePointInfo');
    el.profilePointHint = $('profilePointHint');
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
    el.serviceHelp = $('servicePointHint');
    el.serviceControlsBody = $('serviceControlsBody');
    el.serviceControlsToggle = $('serviceControlsToggle');
    el.serviceSetPoint = $('serviceSetPoint');
    el.serviceCancelPoint = $('serviceCancelPoint');
    el.serviceCandidatePin = $('serviceCandidatePin');
    el.serviceRemovePoint = $('serviceRemovePoint');
    el.serviceSelectedInfo = $('serviceSelectedInfo');
    el.serviceOwnPointInfo = $('serviceOwnPointInfo');
    el.serviceParticipantNotice = $('serviceParticipantNotice');
    el.serviceNoticeClose = $('serviceNoticeClose');
    el.mapMenuButton.addEventListener('click', function () {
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
        setMapStatus('Не удалось скопировать ссылку на карту.');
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

    var groupChatId = new URLSearchParams(window.location.search).get('chat_id') || '';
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
    bindProfilePointMap();
    bindEvents();
    state.auth = await window.check_auth(false);
    if (state.map) bindProfilePointMap();
    await loadBotData();
    try { await loadServiceProfile(); } catch (error) { setText(el.profilePointInfo, 'Не удалось загрузить личную точку.'); }
    await loadRentals();
  }

  window.addEventListener('DOMContentLoaded', init);
})();
