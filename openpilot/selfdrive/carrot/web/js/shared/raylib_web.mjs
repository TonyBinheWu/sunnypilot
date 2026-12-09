// Browser UI skins use the same raylib image routines as the native build.
// Cache the small compiled module; each rendering session owns and releases its pixels.
let tilesModule;
function loadTiles() {
  if (!tilesModule) {
    tilesModule = fetch(new URL('../../vendor/raylib/tiles.wasm', import.meta.url))
      .then(response => {
        if (!response.ok) throw new Error(`raylib tiles HTTP ${response.status}`);
        return response.arrayBuffer();
      })
      .then(bytes => WebAssembly.compile(bytes))
      .catch(error => { tilesModule = undefined; throw error; });
  }
  return tilesModule;
}

function rgba(bytes) {
  if (!bytes) return 0;
  const [r, g, b, a = 255] = bytes;
  return ((r << 24) | (g << 16) | (b << 8) | a) >>> 0;
}

export async function createRaylibCanvas(canvas, width, height) {
  if (![width, height].every(v => Number.isInteger(v) && v > 0 && v <= 96)) {
    throw new RangeError('raylib tile dimensions must be between 1 and 96 pixels');
  }
  let api = (await WebAssembly.instantiate(await loadTiles())).exports;
  api._initialize();
  canvas.width = width;
  canvas.height = height;
  let ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('2D canvas unavailable');
  const start = api.tile_begin(width, height);
  let image = new ImageData(new Uint8ClampedArray(api.memory.buffer, start, width * height * 4), width, height);
  return {
    draw(items) {
      if (!api) throw new Error('raylib canvas disposed');
      api.tile_begin(width, height);
      for (const item of items) {
        api.tile_rect(Math.round(item.x), Math.round(item.y), Math.round(item.width), Math.round(item.height),
                      item.radius || 0, rgba(item.fill), rgba(item.border), Math.max(0, Math.round(item.borderWidth || 0)));
      }
      ctx.putImageData(image, 0, 0);
    },
    dispose() {
      api = image = ctx = null;
    },
  };
}
