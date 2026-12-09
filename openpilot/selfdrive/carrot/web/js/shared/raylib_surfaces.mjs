// Render eligible control and panel surfaces once per style. The DOM retains text,
// icons, hit testing, accessibility, focus and page layout on every platform.
const surfaces = [
  'button', 'a.btn', 'main section', '.metric', '.chip', '.card', '.tools-group', '.setting', '.setting-group-card', '.egpu-model-card',
  '.manager-actions > a', '.manager-metrics > div', '.manager-list', '.manager-page', '.c-segmented-control',
  '.model-library', '.setting-tabbar', '.logs-tabs', '.app-dialog__sheet', '.terminal-toolbar',
  '.tools-console-shell', '.preference-section', '.drive-cards article', '.topbar', '.dock',
].join(',');
const attribute = 'data-raylib-tile';
const nativeStates = [':disabled', '[aria-disabled="true"]', ':focus-visible', ':active', ':is(button,a):hover'];
const nativeState = nativeStates.join(',');
const paintState = nativeStates.map(state => ':not(' + state + ')').join('');
const tilePixels = 96, pixelRatio = 2, maxTiles = 48;

function rgba(value) {
  // color-mix() used by the manager themes is serialized in the sRGB space.
  const srgb = value.match(/^color\(srgb ([\d.+-]+) ([\d.+-]+) ([\d.+-]+)(?: \/ ([\d.]+))?\)$/);
  if (srgb) return [srgb[1], srgb[2], srgb[3], srgb[4] ?? 1].map(n => Math.round(255*Math.min(1,Math.max(0,Number(n)))));
  const match = value.match(/^rgba?\(([^)]+)\)$/);
  if (!match) return null;
  const parts = match[1].split(',').map(Number);
  if ((parts.length !== 3 && parts.length !== 4) || parts.some(v => !Number.isFinite(v))) return null;
  return [...parts.slice(0, 3), Math.round(255 * (parts[3] ?? 1))];
}

export function surfaceStyle(css, element) {
  if (css.backgroundImage !== 'none' || css.boxShadow.includes('inset')) return null;
  const fill = rgba(css.backgroundColor);
  // Translucent materials need the original stacking/blending context.
  if (!fill || fill[3] !== 255) return null;
  const corners = ['TopLeft', 'TopRight', 'BottomLeft', 'BottomRight'].map(s => css['border' + s + 'Radius']);
  if (!corners.every(r => r === corners[0] && /^\d+(?:\.\d+)?px$/.test(r))) return null;
  let radius = Number.parseFloat(corners[0]);
  if (radius > 22 && element) {
    // Category pills specify 99px. CSS limits the used radius to half the
    // shorter edge, which fits a small nine-slice tile on normal-height tabs.
    const bounds = element.getBoundingClientRect();
    radius = Math.min(radius, bounds.width / 2, bounds.height / 2);
  }
  const edges = ['Top', 'Right', 'Bottom', 'Left'];
  const sides = edges.map(s => [css['border' + s + 'Style'], css['border' + s + 'Width'], css['border' + s + 'Color']]);
  const [line, width, color] = sides[0];
  if (!sides.every(([s,w,c]) => s === line && w === width && (line === 'none' || c === color)) || !['none', 'solid'].includes(line)) return null;
  const borderWidth = line === 'none' ? 0 : Number.parseFloat(width);
  const border = borderWidth ? rgba(color) : fill;
  if (!Number.isFinite(borderWidth) || !border || radius > 22 || borderWidth > 6) return null;
  const inset = Math.ceil(Math.max(radius, borderWidth)) + 1;
  return {fill, border, radius, borderWidth, inset};
}

// Only visible styles are requested. A batch shares one small raster surface;
// same-origin cockpit frames also share the bounded cache of encoded tiles.
function createTileCache() {
  const tiles = new Map();
  let pending = Promise.resolve();
  return function renderTiles(styles) {
    const render = async () => {
      const result = new Map();
      let renderer;
      try {
        for (const [key, style] of styles) {
          let url = tiles.get(key);
          if (!url) {
            if (!renderer) {
              const {createRaylibCanvas} = await import('/js/shared/raylib_web.mjs');
              const canvas = document.createElement('canvas');
              renderer = {canvas, painter:await createRaylibCanvas(canvas, tilePixels, tilePixels)};
            }
            renderer.painter.draw([{...style, x:0, y:0, width:tilePixels, height:tilePixels,
              radius:style.radius*pixelRatio, borderWidth:style.borderWidth*pixelRatio}]);
            url = renderer.canvas.toDataURL('image/png');
            if (!url.startsWith('data:image/png;')) throw new Error('Surface encoding failed');
          }
          tiles.delete(key);
          tiles.set(key, url);
          if (tiles.size > maxTiles) tiles.delete(tiles.keys().next().value);
          result.set(key, url);
        }
      } finally {
        renderer?.painter.dispose();
      }
      return result;
    };
    const next = pending.then(render);
    pending = next.catch(() => {});
    return next;
  };
}

function install() {
  if (!window.IntersectionObserver || !window.MutationObserver || !window.WebAssembly) return;
  const styleNode = document.createElement('style');
  document.head.append(styleNode);
  let owner = window;
  try { if (window.top.location.origin === location.origin) owner = window.top; } catch {}
  // A child that loads first keeps its own cache until the top-level renderer
  // starts. The parent must never retain a removed frame's rendering closure.
  const localTiles = window.CarrotRaylibTiles ??= createTileCache();
  const renderTiles = groups => (owner.CarrotRaylibTiles || localTiles)(groups);
  const visible = new Set();
  let revision = 0, queued = 0, painting = false, active = false, failed = false;
  const forced = window.matchMedia('(forced-colors: active)');

  function schedule() {
    revision++;
    if (active && !failed && !painting && !queued) queued = requestAnimationFrame(paint);
  }
  async function paint() {
    queued = 0;
    if (!active) return;
    const current = revision, groups = new Map(), selected = new Map();
    for (const node of visible) {
      if (!node.isConnected || node.matches(nativeState)) continue;
      const spec = surfaceStyle(getComputedStyle(node), node);
      if (!spec) continue;
      const key = JSON.stringify(spec);
      if (groups.size === maxTiles && !groups.has(key)) continue;
      groups.set(key, spec);
      selected.set(node, key);
    }
    painting = true;
    try {
      const urls = await renderTiles(groups);
      if (!active || current !== revision) return;
      const ids = new Map(), rules = [];
      for (const [key, url] of urls) {
        const id = String(ids.size), inset = groups.get(key).inset;
        ids.set(key, id);
        // Inverted, focused, hovered or disabled controls keep their exact
        // native state styling while styles and dynamically inserted rows settle.
        // The management theme applies an important border shorthand under a
        // page ID; it otherwise resets border-image on every directory action.
        const selector = ':is(#pageTools,#pageSetting,body) [' + attribute + '="' + id + '"]' + paintState;
        rules.push(selector + '{border-image:url("' + url + '") ' + inset*pixelRatio + ' fill / ' + inset + 'px !important}');
      }
      const css = rules.join('\n');
      if (styleNode.textContent !== css) styleNode.textContent = css;
      for (const node of visible) {
        const id = ids.get(selected.get(node));
        if (id === undefined) node.removeAttribute(attribute);
        else if (node.getAttribute(attribute) !== id) node.setAttribute(attribute, id);
      }
    } catch {
      // Module loading, CSP, memory limits and older WebViews retain authored CSS.
      failed = true;
      stop();
    } finally {
      painting = false;
      if (active && current !== revision) schedule();
    }
  }

  const intersection = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      if (isIntersecting && target.isConnected) visible.add(target);
      else { visible.delete(target); target.removeAttribute(attribute); }
    }
    schedule();
  });
  function visit(root, add) {
    if (root.nodeType !== 1) return;
    const apply = node => {
      if (add) intersection.observe(node);
      else {intersection.unobserve(node); visible.delete(node); node.removeAttribute(attribute);}
    };
    if (root.matches(surfaces) || (!add && root.hasAttribute(attribute))) apply(root);
    root.querySelectorAll(surfaces).forEach(apply);
  }
  const observer = new MutationObserver(records => {
    let change = false;
    for (const r of records) {
      if (r.type === 'childList') {
        for (const node of r.removedNodes) visit(node, false);
        for (const node of r.addedNodes) visit(node, true);
        continue;
      }
      if (r.oldValue === r.target.getAttribute(r.attributeName)) continue;
      if (r.target === document.documentElement || r.target === document.body || visible.has(r.target) ||
          r.target.matches('dialog,[role="tabpanel"],.page')) {
        // Clear a recolored control before any asynchronous painting.
        r.target.removeAttribute(attribute);
        change = true;
      }
    }
    if (change) schedule();
  });
  function stop() {
    active = false;
    revision++;
    if (queued) cancelAnimationFrame(queued);
    queued = 0;
    observer.disconnect();
    intersection.disconnect();
    for (const node of visible) node.removeAttribute(attribute);
    visible.clear();
    styleNode.textContent = '';
  }
  function sync() {
    if (document.hidden || forced.matches || failed) {stop(); return;}
    if (active) return;
    active = true;
    visit(document.body, true);
    observer.observe(document.documentElement, {subtree:true, childList:true, attributes:true, attributeOldValue:true,
      attributeFilter:['class','style','hidden','open','disabled','aria-disabled','aria-pressed','aria-selected','aria-current','data-theme','data-bs-theme','data-manager-theme','data-state','data-panel','data-page']});
  }
  forced.addEventListener?.('change', sync);
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', schedule);
  window.addEventListener('resize', schedule);
  const restoreAfterInteraction = event => {
    const node = event.target.closest?.(surfaces);
    if (active && node && visible.has(node) && !node.hasAttribute(attribute)) schedule();
  };
  document.addEventListener('pointerout', restoreAfterInteraction);
  document.addEventListener('focusout', restoreAfterInteraction);
  document.addEventListener('visibilitychange', sync);
  window.addEventListener('pagehide', stop);
  window.addEventListener('pageshow', sync);
  sync();
}

if (typeof document !== 'undefined') install();
