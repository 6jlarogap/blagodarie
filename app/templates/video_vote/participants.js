(() => {
  const element = (name) => document.getElementById('vote-participants-' + name);
  const dialog = document.getElementById('vote-participants');
  const openButton = element('open');
  const range = element('range');
  const segment = element('segment');
  const status = element('status');
  const visual = element('visual');
  const list = element('list');
  const mapButton = element('map');
  const sphereButton = element('sphere');
  const svgNS = 'http://www.w3.org/2000/svg';
  let request;
  let interval;
  let generation = 0;
  let pending = false;
  let mode = 'map';
  let query = '';
  let data;
  let map;
  let markers;
  let lastRequest = 0;

  function shape(parent, tag, attributes) {
    const node = document.createElementNS(svgNS, tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
    parent.append(node);
    return node;
  }

  let mapAssets = 'idle';

  function loadAsset(tag, attributes) {
    const asset = Object.assign(document.createElement(tag), {
      ...attributes,
      referrerPolicy: 'origin',
    });
    return new Promise((resolve, reject) => {
      asset.onload = resolve;
      asset.onerror = reject;
      document.head.append(asset);
    });
  }

  function renderMap(rows) {
    if (mapAssets !== 'ready') {
      if (mapAssets === 'idle') {
        mapAssets = 'loading';
        const base = 'https://unpkg.com/leaflet@1.9.4/dist/';
        Promise.all([
          loadAsset('link', { rel: 'stylesheet', href: base + 'leaflet.css' }),
          loadAsset('script', {
            src: base + 'leaflet.js',
            integrity: 'sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=',
            crossOrigin: 'anonymous',
          }),
        ]).then(() => {
          mapAssets = window.L ? 'ready' : 'failed';
          render();
        }, () => {
          mapAssets = 'failed';
          render();
        });
      }
      visual.textContent = mapAssets === 'failed' ? 'Не удалось загрузить карту.' : 'Карта загружается…';
      return;
    }
    const L = window.L;
    const opening = !map;
    if (opening) {
      const canvas = document.createElement('div');
      canvas.className = 'vote-participants-map-canvas';
      canvas.setAttribute('aria-label', 'Карта участников');
      visual.replaceChildren(canvas);
      map = L.map(canvas, { minZoom: 0, maxZoom: 12, worldCopyJump: false });
      // The fixed world tile keeps the selected region and participant locations local.
      L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        minNativeZoom: 0,
        maxNativeZoom: 0,
        noWrap: true,
        referrerPolicy: 'origin',
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      }).addTo(map);
      L.control.scale({ imperial: false }).addTo(map);
      markers = L.featureGroup().addTo(map);
    }
    markers.clearLayers();
    for (const row of rows) {
      const name = document.createElement('span');
      name.textContent = row.name;
      L.circleMarker([row.latitude, row.longitude], { radius: 6, color: '#1766a5' })
        .bindTooltip(name).addTo(markers);
    }
    if (opening) {
      map.fitBounds(markers.getBounds(), { maxZoom: rows.length === 1 ? 3 : 10, padding: [24, 24] });
    }
  }

  function renderSphere(rows) {
    const plot = shape(visual, 'svg', { viewBox: '0 0 360 180', 'aria-hidden': 'true' });
    shape(plot, 'circle', { cx: 180, cy: 90, r: 82, fill: 'none', stroke: '#9ab8cd' });
    shape(plot, 'ellipse', { cx: 180, cy: 90, rx: 42, ry: 82, fill: 'none', stroke: '#c4d5e0' });
    shape(plot, 'ellipse', { cx: 180, cy: 90, rx: 82, ry: 28, fill: 'none', stroke: '#c4d5e0' });
    rows.forEach((row, index) => {
      const azimuth = index * Math.PI * (3 - Math.sqrt(5));
      const radius = 77 * Math.sqrt((index + 0.5) / rows.length);
      const marker = shape(plot, 'circle', {
        cx: 180 + radius * Math.cos(azimuth),
        cy: 90 + radius * Math.sin(azimuth),
        r: 3,
        fill: '#1766a5',
      });
      shape(marker, 'title', {}).textContent = row.name;
    });
  }

  function render() {
    const rows = data?.[mode] || [];
    if (mode !== 'map' || !rows.length) {
      if (map) map.remove();
      map = undefined;
      visual.replaceChildren();
    }
    if (rows.length) {
      if (mode === 'map') renderMap(rows);
      else renderSphere(rows);
    }
    list.replaceChildren();
    for (const row of rows) {
      const item = document.createElement('li');
      item.textContent = mode === 'map' ? row.name + ' (' + row.latitude + ', ' + row.longitude + ')' : row.name;
      list.append(item);
    }
  }

  function clear(message = '') {
    generation += 1;
    pending = false;
    data = undefined;
    status.textContent = message;
    render();
  }

  async function refresh(force = false) {
    if (!dialog.open || !request || pending || query === null) return;
    if (!force && Date.now() - lastRequest < 4500) return;
    const current = generation;
    pending = true;
    lastRequest = Date.now();
    try {
      const response = await request(query);
      if (!response.ok) throw new Error();
      const result = await response.json();
      if (current !== generation) return;
      data = result;
      status.textContent = data[mode].length ? '' : 'Нет участников для этого представления.';
      render();
    } catch {
      if (current === generation) clear('Не удалось загрузить участников.');
    } finally {
      if (current === generation) pending = false;
    }
  }

  function selectMode(next) {
    mode = next;
    mapButton.setAttribute('aria-pressed', mode === 'map');
    sphereButton.setAttribute('aria-pressed', mode === 'sphere');
    if (data) status.textContent = data[mode].length ? '' : 'Нет участников для этого представления.';
    render();
  }

  window.liveVoteParticipants = {
    initialize(load) {
      request = load;
    },
    setAvailable(available) {
      openButton.hidden = !available;
      if (available) return;
      if (dialog.open) dialog.close();
      clear();
    },
    refresh,
  };
  openButton.addEventListener('click', () => {
    dialog.showModal();
    refresh(true);
    interval = window.setInterval(refresh, 5000);
  });
  element('close').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    window.clearInterval(interval);
    clear();
  });
  mapButton.addEventListener('click', () => selectMode('map'));
  sphereButton.addEventListener('click', () => selectMode('sphere'));
  range.addEventListener('change', () => {
    segment.hidden = range.value === 'all';
    query = segment.hidden ? '' : null;
    clear(segment.hidden ? '' : 'Укажите начало и конец отрезка.');
    refresh(true);
  });
  segment.addEventListener('input', () => {
    query = null;
    clear('Нажмите «Показать», чтобы применить отрезок.');
  });
  segment.addEventListener('submit', (event) => {
    event.preventDefault();
    const bounds = new FormData(segment);
    if (Number(bounds.get('start')) > Number(bounds.get('end'))) {
      clear('Начало отрезка должно быть не позже конца.');
      return;
    }
    query = '?' + new URLSearchParams(bounds);
    clear();
    refresh(true);
  });
})();
