(function () {
  'use strict';
  window.createMapAddressSearch = function (config) {
    var form = document.createElement('form');
    form.className = 'map-address-search';
    form.hidden = true;
    var idPrefix = config.idPrefix || 'mapAddress';
    var attribution = '<small>Поиск: Nominatim · данные <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors</a></small>';
    var feedback = '<p role="status"></p><div id="' + idPrefix + 'Results" class="map-address-results"></div>' + attribution;
    form.innerHTML = config.input ? '<button type="submit">Найти место</button>' + feedback : '<button type="button" class="map-address-toggle" aria-expanded="false">Поиск адреса</button><div class="map-address-body" hidden><label for="' + idPrefix + 'Query">Адрес или место</label><div class="map-address-entry"><input id="' + idPrefix + 'Query" type="search" autocomplete="off" placeholder="Адрес или место"><button type="submit">Найти</button></div>' + feedback + '</div>';
    config.panel.appendChild(form);
    var input = config.input || form.querySelector('input');
    var toggle = !config.input && form.querySelector('.map-address-toggle');
    var body = form.querySelector('.map-address-body');
    if (toggle) toggle.addEventListener('click', function () {
      body.hidden = !body.hidden;
      toggle.setAttribute('aria-expanded', String(!body.hidden));
      if (!body.hidden) input.focus();
    });
    var status = form.querySelector('[role="status"]');
    var results = form.querySelector('.map-address-results');
    var generation = 0, active = false;
    function clear() { results.textContent = ''; status.textContent = ''; }
    input.addEventListener('input', function () { generation++; clear(); });
    form.addEventListener('submit', async function (event) {
      event.preventDefault();
      var query = input.value.trim();
      var current = ++generation;
      clear();
      if (!query || !active) return;
      status.textContent = 'Ищем адрес…';
      try {
        var url = 'https://nominatim.openstreetmap.org/search?' + new URLSearchParams({ q: query, format: 'geojson', 'accept-language': 'ru', limit: '5' });
        var response = await fetch(url, { credentials: 'omit', referrerPolicy: 'origin' });
        if (!response.ok) throw new Error('search failed');
        var data = await response.json();
        if (!active || generation !== current) return;
        var features = Array.isArray(data.features) ? data.features : [];
        features.forEach(function (feature) {
          if (!feature) return;
          var coords = feature.geometry && feature.geometry.coordinates;
          var props = feature.properties || {};
          if (!Array.isArray(coords) || !Number.isFinite(coords[0]) || !Number.isFinite(coords[1]) || Math.abs(coords[0]) > 180 || Math.abs(coords[1]) > 90) return;
          var label = props.display_name;
          if (!label) return;
          var button = document.createElement('button');
          button.type = 'button';
          button.textContent = label;
          button.addEventListener('click', function () {
            if (!active || generation !== current) return;
            config.selectPoint(coords[1], coords[0]);
            clear();
            if (toggle) {
              input.value = label;
              body.hidden = true;
              toggle.setAttribute('aria-expanded', 'false');
              toggle.focus();
            }
          });
          results.appendChild(button);
        });
        status.textContent = results.children.length ? 'Выберите адрес' : 'Ничего не найдено';
      } catch (error) {
        if (active && generation === current) status.textContent = 'Не удалось найти адрес. Повторите попытку.';
      }
    });
    return {
      open: function () { active = true; form.hidden = false; if (toggle) { body.hidden = true; toggle.setAttribute('aria-expanded', 'false'); input.value = ''; } clear(); },
      close: function () { active = false; form.hidden = true; generation++; clear(); }
    };
  };
})();
(function () {
  'use strict';
  window.createMapPointPicker = function (config) {
    var state = {}, el = config.elements;
    function setText(element, text) { element.textContent = text; }
    function selectPoint(picker, lat, lng) {
      if (!picker || state.picker !== picker || picker.busy || !Number.isFinite(lat) || !Number.isFinite(lng) || lat < -90 || lat > 90 || lng < -180 || lng > 180) return;
      picker.locationRequest = null;
      if (el.locate) el.locate.disabled = false;
      var map = config.map(), center = map.getCenter();
      map.setView([lat, lng + 360 * Math.round((center.lng - lng) / 360)], Math.max(map.getZoom(), 15), { animate: false });
      picker.moved = true;
      el.save.disabled = false;
      setText(el.status, picker.options.info || '');
    }
    var addressSearch = window.createMapAddressSearch && window.createMapAddressSearch({
      panel: el.panel, selectPoint: function (lat, lng) { selectPoint(state.picker, lat, lng); }
    });
    if (el.locate) el.locate.addEventListener('click', function () {
      var picker = state.picker;
      if (!picker || picker.busy || !picker.options.personalPoint) return;
      var request = picker.locationRequest = {};
      var timeout = window.setTimeout(failure, 15000);
      el.locate.disabled = true;
      setText(el.status, 'Определяем ваше местоположение…');
      function success(coords) {
        window.clearTimeout(timeout);
        if (state.picker !== picker || picker.busy || picker.locationRequest !== request) return;
        el.locate.disabled = false;
        if (!coords || !Number.isFinite(coords.latitude) || !Number.isFinite(coords.longitude) || Math.abs(coords.latitude) > 90 || Math.abs(coords.longitude) > 180) {
          picker.locationRequest = null;
          setText(el.status, 'Не удалось определить местоположение. Передвиньте карту вручную.');
          return;
        }
        selectPoint(picker, coords.latitude, coords.longitude);
      }
      function failure() {
        window.clearTimeout(timeout);
        if (state.picker !== picker || picker.busy || picker.locationRequest !== request) return;
        el.locate.disabled = false;
        picker.locationRequest = null;
        setText(el.status, 'Не удалось определить местоположение. Проверьте разрешение или передвиньте карту вручную.');
      }
      function browserLocation() {
        if (!window.navigator || !window.navigator.geolocation) return failure();
        window.navigator.geolocation.getCurrentPosition(function (position) { success(position.coords); }, failure, { enableHighAccuracy: true, timeout: 15000 });
      }
      var app = window.Telegram && window.Telegram.WebApp;
      var manager = app && app.LocationManager;
      if (manager && app.isVersionAtLeast && app.isVersionAtLeast('8.0')) {
        manager.init(function () {
          if (state.picker !== picker || picker.busy || picker.locationRequest !== request) return;
          if (manager.isLocationAvailable) manager.getLocation(function (coords) { if (coords) success(coords); else failure(); });
          else browserLocation();
        });
      } else browserLocation();
    });
    function open(options) {
      if (!config.map() || state.picker) return;
      var center = config.map().getCenter();
      var picker = {
        options: options, center: [center.lat, center.lng], zoom: config.map().getZoom(),
        focus: document.activeElement, moved: Boolean(options.coords || options.tapToSave), busy: false,
        required: Boolean(options.required)
      };
      state.picker = picker;
      config.setPicker(picker);
      if (addressSearch && options.personalPoint) addressSearch.open();
      if (config.onOpen) config.onOpen();
      if (config.map().closePopup) config.map().closePopup();
      config.classList.add(config.className);
      el.panel.hidden = false;
      el.pin.hidden = false;
      el.remove.hidden = !options.remove;
      el.cancel.hidden = picker.required;
      if (el.locate) { el.locate.hidden = !options.personalPoint; el.locate.disabled = false; }
      el.save.disabled = !picker.moved;
      if (options.titleRequired) {
        picker.title = document.createElement('input');
        picker.title.type = 'text';
        picker.title.required = true;
        picker.title.maxLength = 255;
        picker.title.placeholder = 'Название встречи';
        picker.title.setAttribute('aria-label', picker.title.placeholder);
        picker.title.style.minHeight = '48px';
        el.panel.prepend(picker.title);
      }
      el.cancel.disabled = el.remove.disabled = false;
      setText(el.status, options.info || '');
      if (options.coords && !options.keepCenter) {
        var lng = options.coords[1];
        config.map().setView([options.coords[0], lng + 360 * Math.round((center.lng - lng) / 360)], picker.zoom, { animate: false });
      }
      var initial = config.map().getCenter();
      picker.initial = [initial.lat, initial.lng];
      if (!state.movementBound) {
        state.movementBound = true;
        config.map().on('click', function (event) {
          var active = state.picker;
          if (!active || active.busy || !event.latlng) return;
          if (active.options.tapToSave) write(false, event.latlng);
          if (active.options.pickOnTap) {
            config.map().setView([event.latlng.lat, event.latlng.lng], config.map().getZoom(), { animate: false });
            active.moved = true;
            el.save.disabled = false;
          }
        });
        config.map().on('dragstart', function () {
          if (!state.picker || state.picker.busy) return;
          state.picker.gesture = true;
          if (state.picker.locationRequest) {
            state.picker.locationRequest = null;
            el.locate.disabled = false;
            setText(el.status, state.picker.options.info || '');
          }
        });
        config.map().on('moveend', function () {
          var active = state.picker;
          if (!active || active.busy || !active.gesture || !active.initial) return;
          var current = config.map().getCenter();
          if (current.lat !== active.initial[0] || current.lng !== active.initial[1]) {
            active.moved = true;
            el.save.disabled = false;
          }
        });
      }
      el.panel.focus();
    }

    function close(restore) {
      var picker = state.picker;
      if (!picker || picker.busy || (restore && picker.required && !(config.allowRequiredClose && config.allowRequiredClose()))) return;
      if (addressSearch && picker.options.personalPoint) addressSearch.close();
      if (picker.title) picker.title.remove();
      state.picker = null;
      config.setPicker(null);
      if (restore) config.map().setView(picker.center, picker.zoom, { animate: false });
      config.classList.remove(config.className);
      el.panel.hidden = true;
      el.pin.hidden = true;
      if (config.onClose) config.onClose(picker);
      if (restore && picker.options.onCancel) picker.options.onCancel();
    }

    async function write(remove, latlng) {
      var picker = state.picker;
      if (!picker || picker.busy || (!remove && !picker.moved)) return;
      if (remove && (!picker.options.remove || !window.confirm('Удалить точку?'))) return;
      var center = config.map().getCenter();
      var position = latlng || center;
      var point = { latitude: Number(position.lat), longitude: Number(position.lng) };
      if (!Number.isFinite(point.latitude) || !Number.isFinite(point.longitude) || point.latitude < -90 || point.latitude > 90) {
        setText(el.status, 'Не удалось определить точку. Передвиньте карту.');
        return;
      }
      if (picker.title) {
        point.title = picker.title.value.trim();
        if (!point.title) {
          setText(el.status, 'Введите название встречи.');
          picker.title.focus();
          return;
        }
      }
      point.longitude = ((point.longitude + 180) % 360 + 360) % 360 - 180;
      var savedCenter = [center.lat, center.lng], savedZoom = config.map().getZoom();
      window.clearMiniAppError(el.status);
      picker.busy = true;
      picker.locationRequest = null;
      if (addressSearch && picker.options.personalPoint) addressSearch.close();
      el.save.disabled = el.cancel.disabled = el.remove.disabled = true;
      if (el.locate) el.locate.disabled = true;
      try {
        await picker.options.write(remove, point);
        if (state.picker !== picker) return;
        config.map().setView(savedCenter, savedZoom, { animate: false });
        picker.busy = false;
        if (remove && picker.options.requiredAfterRemove) {
          picker.required = true;
          picker.moved = false;
          picker.gesture = false;
          picker.initial = savedCenter;
          picker.options.remove = false;
          el.cancel.hidden = el.remove.hidden = true;
          el.save.disabled = true;
          if (el.locate) el.locate.disabled = false;
          if (addressSearch && picker.options.personalPoint) addressSearch.open();
        } else {
          close(false);
        }
        if (config.afterWrite) await config.afterWrite(remove);
        setText(el.toast, config.toast ? config.toast(remove) : remove ? 'Точка удалена' : 'Точка сохранена');
        window.clearTimeout(state.toastTimer);
        state.toastTimer = window.setTimeout(function () { setText(el.toast, ''); }, 2500);
      } catch (error) {
        if (state.picker !== picker) return;
        picker.busy = false;
        el.save.disabled = !picker.moved;
        el.cancel.disabled = el.remove.disabled = false;
        if (el.locate) el.locate.disabled = false;
        if (addressSearch && picker.options.personalPoint) addressSearch.open();
        window.showMiniAppError(el.status, {
          title: remove ? 'Не удалось убрать точку.' : 'Не удалось сохранить точку.',
          operation: 'Изменение точки', error: error
        });
        return;
      }
      if (picker.options.refresh) await picker.options.refresh(remove);
    }

    return { open: open, close: close, write: write };
  };
})();
