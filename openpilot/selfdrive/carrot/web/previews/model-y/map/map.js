/* Offline, public-location route preview. Map coordinates use the local vector-tile grid. */
const ROUTES = {
  '101': { name: '台北 101', meters: 2185, minutes: 4, turn: 'slight right', nextStreet: '嘉興街216巷', turnMeters: 600 },
  memorial: { name: '國父紀念館', meters: 2087, minutes: 4, turn: 'slight right', nextStreet: '嘉興街216巷', turnMeters: 600 },
  park: { name: '大安森林公園', meters: 1796, minutes: 4, turn: 'right', nextStreet: '敦化南路二段', turnMeters: 130 },
};

const COLORS = {
  light: {
    ground: '#eae8e1', groundLine: '#d8d7d0', building: '#dad9d1', buildingEdge: '#d0d0c9',
    green: '#c4d8bc', campus: '#dfded1', water: '#b6d7df', alley: '#f5f3ed',
    minor: '#fdfcf8', arterial: '#fffcf4', highway: '#fff2c7', casing: '#c8c6bf',
    railway: '#b8b5ac', street: '#717471', neighborhood: '#97998f', halo: '#f0eee7',
    landmark: '#6c787a', park: '#648267', metro: '#73939e',
  },
  dark: {
    ground: '#282d33', groundLine: '#32383e', building: '#333a40', buildingEdge: '#3a4147',
    green: '#31463c', campus: '#303833', water: '#284958', alley: '#3d4449',
    minor: '#49515a', arterial: '#59616a', highway: '#685f50', casing: '#30363a',
    railway: '#595953', street: '#a9b0b7', neighborhood: '#939da1', halo: '#2f353a',
    landmark: '#9dacae', park: '#90b09a', metro: '#93acb7',
  },
};

const namedPlaces = {
  '台北 101': '101', '國父紀念館': 'memorial', '大安森林公園': 'park',
};
const neighborhoods = [
  [2870, 1860, '信 義 區'], [1775, 1575, '大 安 區'], [2570, 915, '松 山 區'],
];
const extent = [4096, 3072];
// Literal URLs also let the single-file offline build embed every tile.
const tileSources = [
  new URL('./tile-0.json', import.meta.url), new URL('./tile-1.json', import.meta.url),
  new URL('./tile-2.json', import.meta.url), new URL('./tile-3.json', import.meta.url),
  new URL('./tile-4.json', import.meta.url), new URL('./tile-5.json', import.meta.url),
  new URL('./tile-6.json', import.meta.url), new URL('./tile-7.json', import.meta.url),
  new URL('./tile-8.json', import.meta.url), new URL('./tile-9.json', import.meta.url),
  new URL('./tile-10.json', import.meta.url), new URL('./tile-11.json', import.meta.url),
];
const clamp = (n, a, b) => Math.min(Math.max(n, a), b);
const font = (size, weight = 500) => weight + ' ' + size + 'px system-ui, "Microsoft JhengHei", sans-serif';
const gap = (p, q) => Math.hypot(p.x - q.x, p.y - q.y);
const between = (p, q) => ({ x: (p.x + q.x) / 2, y: (p.y + q.y) / 2 });
const turnLabels = { 'slight right': '微向右轉', 'slight left': '微向左轉', 'sharp right': '向右急轉', 'sharp left': '向左急轉', right: '右轉', left: '左轉', uturn: '迴轉', arrive: '抵達目的地' };

function styleCredits(credits, theme) {
  credits.style.background = theme === 'dark' ? '#20252bcc' : '#f9f8f0c9';
  credits.style.color = theme === 'dark' ? '#ced3d4' : '#51585a';
}

export function createMapAttribution(theme = 'light') {
  const credits = document.createElement('div');
  credits.className = 'map-vector-attribution';
  credits.style.cssText = 'position:absolute;inset:auto 5px 3px auto;z-index:1;display:flex;gap:4px;border-radius:3px;padding:1px 4px;font:9px/1.3 system-ui,sans-serif;white-space:nowrap;';
  for (const [text, url] of [['OpenFreeMap', 'https://openfreemap.org/'], ['© OpenMapTiles', 'https://openmaptiles.org/'], ['© OpenStreetMap', 'https://www.openstreetmap.org/copyright']]) {
    const link = document.createElement('a');
    link.href = url;
    link.textContent = text;
    link.target = '_blank';
    link.rel = 'noreferrer';
    link.style.cssText = 'color:inherit;text-decoration:none';
    credits.append(link);
  }
  styleCredits(credits, theme);
  return credits;
}

export function createPreviewMap(container, { theme = 'light', onRouteSelect, routeId = '101', camera } = {}) {
  const canvas = document.createElement('canvas');
  canvas.className = 'map-vector-canvas';
  canvas.style.cssText = 'position:absolute;inset:0;display:block;width:100%;height:100%;touch-action:none;cursor:grab;outline-offset:-3px';
  canvas.tabIndex = 0;
  canvas.setAttribute('role', 'region');
  canvas.setAttribute('aria-label', '台北離線示範地圖，可拖曳、雙指縮放，或使用方向鍵與加減鍵');
  if (getComputedStyle(container).position === 'static') container.style.position = 'relative';
  const credits = createMapAttribution(theme);
  const retry = document.createElement('button');
  retry.type = 'button';
  retry.hidden = true;
  retry.style.cssText = 'position:absolute;z-index:2;top:50%;left:50%;transform:translate(-50%,-50%);padding:8px 12px;border-radius:8px;background:Canvas;color:CanvasText';
  container.append(canvas, credits, retry);
  const ctx = canvas.getContext('2d', { alpha: false });
  const paneElement = container.closest('.map-pane');
  let routeBackground = null, paintedKey = '', paintedProgress = null, placeHits = [], progress = 0;
  let mapData, tiles = [], failed = false, disposed = false, raf = 0;
  let width = 0, height = 0, dpr = 1, scale = 1, homeScale = 1;
  let center = [2300, 1780], manual = false, hits = [];
  if (routeId !== null && !Object.hasOwn(ROUTES, routeId)) routeId = '101';
  let pointerStart, moved = false;
  const pointers = new Map();
  const cancel = new AbortController();
  const listener = { signal: cancel.signal };
  let resolveReady;
  const ready = new Promise(resolve => { resolveReady = resolve; });
  function validSavedCamera() {
    return camera?.routeId === routeId && Array.isArray(camera.center) && camera.center.length === 2 &&
      camera.center.every(Number.isFinite) && Number.isFinite(camera.zoom) && camera.zoom > 0;
  }
  function routeInfo() {
    if (!routeId) return null;
    const data = ROUTES[routeId];
    const traveled = data.meters * progress;
    const remainingMeters = Math.max(0, Math.round(data.meters - traveled));
    const turns = mapData?.routes[routeId].turns;
    const next = turns?.find(([at]) => at >= traveled) || turns?.at(-1);
    const turn = next?.[1] ?? data.turn;
    const nextStreet = next?.[2] || (turn === 'arrive' ? data.name : '前方道路');
    return { id: routeId, ...data, distance: (data.meters / 1000).toFixed(1),
      instruction: turnLabels[turn], turn,
      nextStreet: next ? nextStreet : data.nextStreet,
      turnMeters: next ? Math.max(0, Math.round((next[0] - traveled) / 10) * 10) : data.turnMeters,
      remainingMeters, remainingMinutes: Math.ceil(data.minutes * (1 - progress)), progress };
  }
  function project([x, y]) { return [(x - center[0]) * scale + width / 2, (y - center[1]) * scale + height / 2]; }
  function fit(reset) {
    const points = mapData?.routes[routeId || '101'].points;
    if (!points || !width || !height) return;
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
    const pane = container.getBoundingClientRect();
    const obstacle = selector => paneElement?.querySelector(selector)?.getBoundingClientRect();
    const search = obstacle('.map-search'), card = obstacle('.destination'), controls = obstacle('.map-controls');
    const y0 = search?.height ? search.bottom - pane.top + 25 : height * .13;
    const y1 = card?.height ? card.top - pane.top - 24 : height * .84;
    const x0 = Math.min(width * .13, 78);
    const x1 = (controls?.width ? controls.left - pane.left : width * .98) - 22;
    homeScale = Math.min((x1 - x0) / Math.max(450, right - left), Math.max(48, y1 - y0) / Math.max(250, bottom - top), 1.72);
    homeScale = Math.max(homeScale, width / extent[0], height / extent[1]);
    if (reset || !manual) {
      scale = homeScale;
      center = [(right + left) / 2 + (width - x1 - x0) / (2 * scale),
        (top + bottom) / 2 + (height - y1 - y0) / (2 * scale)];
      manual = false;
    }
    constrain();
  }
  function constrain() {
    scale = clamp(scale, Math.max(width / extent[0], height / extent[1], homeScale * .64), Math.max(4.2, homeScale * 3));
    center = center.map((v, i) => {
      const margin = (i ? height : width) / scale / 2;
      return clamp(v, Math.min(margin, extent[i] / 2), Math.max(extent[i] - margin, extent[i] / 2));
    });
  }
  function schedule() { if (!raf && !disposed) raf = requestAnimationFrame(paint); }
  function resized() {
    const rect = container.getBoundingClientRect();
    width = Math.max(1, Math.round(rect.width));
    height = Math.max(1, Math.round(rect.height));
    dpr = Math.min(2, window.devicePixelRatio || 1, Math.sqrt(3800000 / (width * height)));
    const pixelsWide = Math.round(width * dpr), pixelsHigh = Math.round(height * dpr);
    if (canvas.width !== pixelsWide) canvas.width = pixelsWide;
    if (canvas.height !== pixelsHigh) canvas.height = pixelsHigh;
    fit(false);
    schedule();
  }
  function zoomAt(factor, x, y) {
    const anchor = [center[0] + (x - width / 2) / scale, center[1] + (y - height / 2) / scale];
    manual = true;
    scale *= factor;
    constrain();
    center = [anchor[0] - (x - width / 2) / scale, anchor[1] - (y - height / 2) / scale];
    constrain();
    schedule();
  }
  function pan(dx, dy) {
    manual = true;
    center = [center[0] - dx / scale, center[1] - dy / scale];
    constrain();
    schedule();
  }
  function point(e) {
    const rect = canvas.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }
  canvas.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    const p = point(e);
    pointers.set(e.pointerId, p);
    canvas.setPointerCapture(e.pointerId);
    canvas.style.cursor = 'grabbing';
    if (pointers.size === 1) { pointerStart = p; moved = false; } else moved = true;
  }, listener);
  canvas.addEventListener('pointermove', e => {
    if (!pointers.has(e.pointerId)) return;
    const old = [...pointers.values()], previous = pointers.get(e.pointerId), next = point(e);
    pointers.set(e.pointerId, next);
    if (pointers.size === 1) {
      if (!moved && gap(next, pointerStart) < 4) return;
      moved = true;
      pan(next.x - previous.x, next.y - previous.y);
    } else if (pointers.size === 2) {
      const now = [...pointers.values()], a = between(...old), b = between(...now);
      const dist = gap(...old);
      if (dist > 5) zoomAt(gap(...now) / dist, a.x, a.y);
      pan(b.x - a.x, b.y - a.y);
    }
  }, listener);
  function release(e) {
    if (!pointers.has(e.pointerId)) return;
    const p = point(e);
    if (e.type === 'pointerup' && pointers.size === 1 && !moved) {
      const hit = hits.find(h => p.x >= h.x - 8 && p.x <= h.x + h.w + 8 && p.y >= h.y - 8 && p.y <= h.y + h.h + 8);
      if (hit) {
        setRoute(hit.id);
        onRouteSelect?.(hit.id, routeInfo());
      }
    }
    pointers.delete(e.pointerId);
    if (canvas.hasPointerCapture(e.pointerId)) canvas.releasePointerCapture(e.pointerId);
    if (!pointers.size) canvas.style.cursor = 'grab';
  }
  canvas.addEventListener('pointerup', release, listener);
  canvas.addEventListener('pointercancel', release, listener);
  canvas.addEventListener('wheel', e => {
    e.preventDefault();
    const p = point(e);
    zoomAt(Math.exp(-clamp(e.deltaY * (e.deltaMode ? 16 : 1), -300, 300) * .0025), p.x, p.y);
  }, { ...listener, passive: false });
  canvas.addEventListener('keydown', e => {
    const moves = { ArrowUp: [0, 55], ArrowDown: [0, -55], ArrowLeft: [55, 0], ArrowRight: [-55, 0] };
    if (moves[e.key]) pan(...moves[e.key]);
    else if (['=', '+', '-'].includes(e.key)) zoomAt(e.key === '-' ? 1 / 1.35 : 1.35, width / 2, height / 2);
    else if (e.key === 'Home') { fit(true); schedule(); }
    else return;
    e.preventDefault();
  }, listener);
  function setRoute(id) {
    if (id != null && !Object.hasOwn(ROUTES, id)) return false;
    routeId = id || null;
    camera = null;
    progress = 0;
    fit(true);
    schedule();
    return true;
  }
  function setTheme(value) {
    theme = value === 'dark' ? 'dark' : 'light';
    styleCredits(credits, theme);
    schedule();
  }
  function clearTile(tile) {
    if (!tile.load) return;
    tile.load.controller?.abort();
    tile.load.paths = null;
    tile.load = null;
  }
  function loadTile(tile) {
    const load = { controller: new AbortController(), paths: null, done: false };
    tile.load = load;
    fetch(tile.source, { signal: load.controller.signal })
      .then(response => {
        if (tile.load !== load) return null;
        if (!response.ok) throw new Error('Map tile ' + response.status);
        return response.json();
      }).then(paths => {
        if (tile.load !== load) return;
        const entries = Object.entries(paths);
        if (!entries.length || entries.some(([, svg]) => typeof svg !== 'string' || !svg.startsWith('M'))) {
          throw new Error('Invalid tile geometry');
        }
        load.paths = Object.fromEntries(entries.map(([key, svg]) => [key, new Path2D(svg)]));
      }).catch(() => {
        // A null paths collection marks the tile for explicit retry.
        load.paths = null;
      }).finally(() => {
        if (tile.load !== load) return;
        load.controller = null;
        load.done = true;
        schedule();
      });
  }
  function releaseBackground() {
    if (!routeBackground) return;
    routeBackground.canvas.width = routeBackground.canvas.height = 0;
    routeBackground = null;
  }
  // Only the route and its endpoints change during playback. Save that part
  // of the underlying map without reserving another full-size display.
  function cacheRouteBackground(points) {
    if (progress <= 0 || progress >= 1) return;
    let left = width, top = height, right = 0, bottom = 0;
    for (const world of points) {
      const [x, y] = project(world);
      left = Math.min(left, x); right = Math.max(right, x);
      top = Math.min(top, y); bottom = Math.max(bottom, y);
    }
    const x = Math.max(0, Math.floor((left - 25) * dpr)), y = Math.max(0, Math.floor((top - 30) * dpr));
    const w = Math.min(canvas.width, Math.ceil((right + 25) * dpr)) - x;
    const h = Math.min(canvas.height, Math.ceil((bottom + 25) * dpr)) - y;
    // Redraw the vectors for long routes instead of growing the cache.
    if (w <= 0 || h <= 0 || w * h > 262144) return;
    const copy = document.createElement('canvas');
    copy.width = w; copy.height = h;
    copy.getContext('2d', { alpha: false }).drawImage(canvas, x, y, w, h, 0, 0, w, h);
    routeBackground = {canvas: copy, x, y};
  }
  function paint() {
    raf = 0;
    if (disposed) return;
    const c = COLORS[theme] || COLORS.light;
    canvas.style.background = c.ground;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (!mapData) {
      ctx.fillStyle = c.ground; ctx.fillRect(0, 0, width, height);
      retry.hidden = !failed;
      if (failed) retry.textContent = '預覽地圖未載入 · 重試';
      return;
    }
    const key = [width, height, dpr, theme, routeId, ...center, scale].join('/');
    if (paintedKey === key && paintedProgress === progress) return;
    if (paintedKey === key && routeBackground) {
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.drawImage(routeBackground.canvas, routeBackground.x, routeBackground.y);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      paintRoute();
      paintedProgress = progress;
      if (progress === 0 || progress === 1) releaseBackground();
      return;
    }
    releaseBackground();
    const [ox, oy] = project([0, 0]);
    const visible = [];
    for (const tile of tiles) {
      const [x, y] = tile.at;
      if ((x + 1024) * scale + ox >= -12 && x * scale + ox < width + 12 &&
          (y + 1024) * scale + oy >= -12 && y * scale + oy < height + 12) {
        if (!tile.load) loadTile(tile);
        visible.push(tile);
      } else if (tile.load) clearTile(tile);
    }
    // Leave the last complete image on screen until the new viewport is ready.
    if (visible.some(tile => !tile.load.done)) {
      hits = [];
      paintedKey = '';
      retry.hidden = true;
      return;
    }
    ctx.fillStyle = c.ground; ctx.fillRect(0, 0, width, height);
    ctx.setTransform(dpr * scale, 0, 0, dpr * scale, dpr * ox, dpr * oy);
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    const geometry = (key, fill, stroke, w) => {
      if (fill) ctx.fillStyle = fill;
      if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = w / scale; }
      for (const t of visible) {
        const path = t.load.paths?.[key];
        if (!path) continue;
        if (fill) ctx.fill(path, 'nonzero');
        if (stroke) ctx.stroke(path);
      }
    };
    geometry('campus', c.campus);
    geometry('green', c.green);
    geometry('water', c.water);
    if (scale > .28) geometry('building', c.building, scale > .52 ? c.buildingEdge : null, .48);
    const sw = clamp(Math.sqrt(scale), .55, 1.5);
    geometry('alley', null, c.alley, 1.9 * sw);
    geometry('rail', null, c.railway, 1.35 * sw);
    const roads = [['minor', 3], ['tertiary', 5.1], ['secondary', 5.7], ['primary', 6.7], ['trunk', 7.5], ['motorway', 8.2]];
    for (const [k, w] of roads) geometry(k, null, c.casing, w * sw + 1.7);
    for (const [k, w] of roads) geometry(k, null, k === 'minor' ? c.minor : k === 'trunk' || k === 'motorway' ? c.highway : c.arterial, w * sw);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const reserved = [];
    hits = [];
    const conflicts = (x, y, w, h) => reserved.some(r => x < r.x + r.w && x + w > r.x && y < r.y + r.h && y + h > r.y);
    const reserve = (x, y, w, h) => reserved.push({ x, y, w, h });
    const outlined = (text, x, y, color, size, weight = 500, align = 'center') => {
      ctx.font = font(size, weight); ctx.textAlign = align; ctx.textBaseline = 'middle';
      ctx.lineJoin = 'round'; ctx.strokeStyle = c.halo; ctx.lineWidth = 2.8;
      ctx.strokeText(text, x, y); ctx.fillStyle = color; ctx.fillText(text, x, y);
    };
    const r = mapData.routes[routeId || '101'];
    const start = project(r.points[0]), end = project(r.points.at(-1));
    reserve(start[0] - 22, start[1] - 22, 44, 44);
    if (routeId) reserve(end[0] - 14, end[1] - 33, 28, 35);
    for (const [wx, wy, name] of neighborhoods) {
      const [x, y] = project([wx, wy]);
      if (scale < 1.7 && x > 40 && y > 10 && x < width - 40 && y < height - 14 && !conflicts(x - 36, y - 12, 72, 24)) {
        outlined(name, x, y, c.neighborhood, 16, 650); reserve(x - 40, y - 10, 80, 20);
      }
    }
    for (const [wx, wy, name, kind] of mapData.places) {
      if (scale < .37 && !namedPlaces[name]) continue;
      const [x, y] = project([wx, wy]);
      const isStop = namedPlaces[name] != null;
      if (routeId && namedPlaces[name] === routeId) continue;
      const h = 15, size = isStop ? 12 : 10.5, w = name.length * size + 18;
      if (x < 12 || x + w > width - 8 || y < 16 || y > height - 15 || conflicts(x - 8, y - h / 2 - 3, w + 12, h + 8)) continue;
      const tint = c[kind === 'metro' ? 'metro' : kind === 'park' ? 'park' : 'landmark'];
      ctx.fillStyle = tint;
      ctx.beginPath(); ctx.arc(x, y, 3.1, 0, 2 * Math.PI); ctx.fill();
      outlined(name, x + 6, y, tint, size, isStop ? 600 : 500, 'left');
      reserve(x - 7, y - 10, w + 6, 20);
      if (isStop) hits.push({ id: namedPlaces[name], x: x - 6, y: y - 9, w, h: 18 });
    }
    const named = new Map();
    for (const [wx, wy, deg, name, kind] of mapData.streets) {
      if (kind === 'minor' && scale < .76 || kind === 'tertiary' && scale < .43) continue;
      const [x, y] = project([wx, wy]);
      const angle = deg * Math.PI / 180, labelSize = kind === 'minor' ? 10 : 11, len = name.length * labelSize + 5;
      const w = Math.abs(Math.cos(angle) * len) + Math.abs(Math.sin(angle) * 12);
      const h = Math.abs(Math.sin(angle) * len) + Math.abs(Math.cos(angle) * 12);
      if (x - w / 2 < 3 || y - h / 2 < 3 || x + w / 2 > width - 3 || y + h / 2 > height - 3) continue;
      if (conflicts(x - w / 2 - 5, y - h / 2 - 5, w + 10, h + 10)) continue;
      const prev = named.get(name) || [];
      if (prev.some(p => Math.hypot(p[0] - x, p[1] - y) < 210)) continue;
      prev.push([x, y]); named.set(name, prev);
      ctx.save(); ctx.translate(x, y); ctx.rotate(angle); outlined(name, 0, 0, c.street, labelSize); ctx.restore();
      reserve(x - w / 2 - 4, y - h / 2 - 3, w + 8, h + 6);
    }
    const complete = visible.every(tile => tile.load.paths);
    retry.hidden = complete;
    if (!complete) retry.textContent = '地圖圖磚未完整載入 · 重試';
    cacheRouteBackground(r.points);
    placeHits = hits;
    paintedKey = key;
    paintedProgress = progress;
    paintRoute();
    resolveReady(complete);
  }
  function paintRoute() {
    const r = mapData.routes[routeId || '101'];
    hits = placeHits.slice();
    const distance = r.lengths.at(-1) * (routeId ? progress : 0);
    let index = r.lengths.findIndex(len => len > distance);
    if (index < 1) index = r.points.length - 1;
    const [ax, ay] = r.points[index - 1], [bx, by] = r.points[index];
    const t = clamp((distance - r.lengths[index - 1]) / Math.max(.001, r.lengths[index] - r.lengths[index - 1]), 0, 1);
    const car = project([ax + t * (bx - ax), ay + t * (by - ay)]);
    const end = project(r.points.at(-1));
    if (routeId) {
      ctx.beginPath();
      r.points.forEach((world, i) => { const [x, y] = project(world); if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); });
      ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.strokeStyle = theme === 'dark' ? '#193b64' : '#f5f7fc';
      ctx.lineWidth = 9; ctx.stroke();
      ctx.strokeStyle = progress ? (theme === 'dark' ? '#697787' : '#9fb0c5') : (theme === 'dark' ? '#5998ff' : '#397ce9');
      ctx.lineWidth = 5.8; ctx.stroke();
      if (progress > 0) {
        ctx.beginPath(); ctx.moveTo(...car);
        for (let i = index; i < r.points.length; i++) ctx.lineTo(...project(r.points[i]));
        ctx.strokeStyle = theme === 'dark' ? '#5998ff' : '#397ce9'; ctx.stroke();
      }
      drawPin(ctx, ...end);
      hits.unshift({ id: routeId, x: end[0] - 12, y: end[1] - 26, w: 24, h: 28 });
    }
    drawLocation(ctx, ...car, Math.atan2(by - ay, bx - ax) + Math.PI / 2);
  }
  const observer = new ResizeObserver(resized);
  observer.observe(container);
  for (const child of paneElement?.querySelectorAll('.destination,.map-search,.map-controls') || []) observer.observe(child);
  resized();
  async function loadMetadata() {
    try {
      const response = await fetch(new URL('./xinyi.json', import.meta.url), { signal: cancel.signal });
      if (disposed) return;
      if (!response.ok) throw new Error('Map ' + response.status);
      const data = await response.json();
      if (disposed) return;
      data.places.sort((a, b) => Number(!!namedPlaces[b[2]]) - Number(!!namedPlaces[a[2]]));
      for (const r of Object.values(data.routes)) {
        r.lengths = [0];
        for (let i = 1; i < r.points.length; i++) {
          const [x, y] = r.points[i], [a, b] = r.points[i - 1];
          r.lengths.push(r.lengths.at(-1) + Math.hypot(x - a, y - b));
        }
      }
      tiles = data.tiles.map((at, index) => ({ at, source: tileSources[index], load: null }));
      mapData = data;
      fit(true);
      if (validSavedCamera()) {
        center = camera.center.slice();
        scale = homeScale * camera.zoom;
        manual = true;
        constrain();
      }
      cancelAnimationFrame(raf);
      paint();
    } catch {
      if (!disposed) { failed = true; mapData = null; schedule(); }
      resolveReady(false);
    }
  }
  retry.addEventListener('click', () => {
    if (retry.hidden) return;
    retry.hidden = true;
    if (!mapData) { failed = false; loadMetadata(); return; }
    for (const tile of tiles) if (tile.load?.done && !tile.load.paths) clearTile(tile);
    paintedKey = '';
    schedule();
  }, listener);
  loadMetadata();
  return {
    ready, setTheme, setRoute, getRoute: routeInfo,
    getCamera() {
      if (manual) return { center: center.slice(), zoom: scale / homeScale, routeId };
      // The modal can reopen before the metadata request completes.
      if (!mapData && validSavedCamera()) return { center: camera.center.slice(), zoom: camera.zoom, routeId };
      return null;
    },
    setProgress(value) { if (Number.isFinite(value)) { progress = clamp(value, 0, 1); schedule(); } },
    zoomBy(direction) { zoomAt(1.4 ** clamp(direction, -3, 3), width / 2, height / 2); },
    recenter() { camera = null; fit(true); schedule(); },
    destroy() {
      disposed = true;
      cancel.abort();
      observer.disconnect();
      cancelAnimationFrame(raf);
      for (const tile of tiles) clearTile(tile);
      tiles = []; mapData = null; hits = []; placeHits = []; pointers.clear();
      releaseBackground();
      canvas.width = canvas.height = 0;
      canvas.remove(); credits.remove(); retry.remove();
      resolveReady(false);
    },
  };
}

function drawLocation(ctx, x, y, angle) {
  ctx.save(); ctx.translate(x, y); ctx.rotate(angle);
  ctx.beginPath(); ctx.fillStyle = '#347af224'; ctx.arc(0, 0, 21, 0, 2 * Math.PI); ctx.fill();
  ctx.shadowColor = '#173d6b59'; ctx.shadowBlur = 5; ctx.shadowOffsetY = 1;
  ctx.beginPath(); ctx.moveTo(0, -12); ctx.lineTo(9.5, 9); ctx.quadraticCurveTo(10, 11, 7.5, 10.3);
  ctx.lineTo(0, 7.3); ctx.lineTo(-7.5, 10.3); ctx.quadraticCurveTo(-10, 11, -9.5, 9); ctx.closePath();
  ctx.fillStyle = '#327bf4'; ctx.strokeStyle = 'white'; ctx.lineWidth = 2.4; ctx.stroke(); ctx.fill(); ctx.restore();
}

function drawPin(ctx, x, y) {
  ctx.save(); ctx.translate(x, y);
  ctx.beginPath(); ctx.moveTo(0, .5); ctx.bezierCurveTo(-3, -3, -11, -12, -11, -17);
  ctx.arc(0, -17, 11, Math.PI, Math.PI * 2); ctx.bezierCurveTo(11, -11, 3, -3, 0, .5);
  ctx.fillStyle = '#393f45'; ctx.strokeStyle = '#fff'; ctx.lineWidth = 2;
  ctx.stroke(); ctx.fill(); ctx.beginPath(); ctx.arc(0, -17, 3.3, 0, 2 * Math.PI); ctx.fillStyle = '#fff'; ctx.fill();
  ctx.restore();
}
