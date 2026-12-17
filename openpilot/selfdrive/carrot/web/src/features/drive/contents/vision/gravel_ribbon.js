// Stable texture coordinates follow the projected ribbon as it bends. Limit
// each fleck to one segment so it cannot cross either edge on a tight curve.
const stoneCount = 288;
const stones = Array.from({length:stoneCount}, (_, i) => ({
  length: (i + .5) / stoneCount,
  across: .045 + .91 * ((i * .618034 + .045 * Math.sin(13 * i)) % 1),
  width: .009 + .016 * ((i * .414214) % 1),
}));
const shades = [{r:245,g:228,b:190}, {r:75,g:65,b:55}, {r:196,g:173,b:141}];

export function drawGravelRibbon(geometry, ribbon, rgba) {
  const {left, right, polygon} = ribbon;
  if (!left || left.length < 2 || left.length !== right?.length) return false;
  geometry.drawPolygon(polygon, rgba({r:164,g:141,b:110}, .46), '', 0);
  stones.forEach(({length, across, width}, index) => {
    const pos = length * (left.length - 1);
    const i = Math.floor(pos);
    const a = left[i], b = right[i], c = left[i+1], d = right[i+1];
    const span = Math.hypot(b.x-a.x, b.y-a.y);
    if (span * width < 1) return;
    const height = Math.min(.36, span * width * .55 / Math.max(1, Math.hypot(c.x-a.x, c.y-a.y)));
    const mid = height + (pos - i) * (1 - 2 * height);
    function point(u, v) {
      const t = across + u * width, s = mid + v * height;
      return {
        x: (a.x + (b.x-a.x)*t)*(1-s) + (c.x + (d.x-c.x)*t)*s,
        y: (a.y + (b.y-a.y)*t)*(1-s) + (c.y + (d.y-c.y)*t)*s,
      };
    }
    geometry.drawPolygon([point(-1,.25), point(-.4,-1), point(.85,-.6), point(1,.45), point(.1,1)],
      rgba(shades[index % shades.length], .62), '', 0);
  });
  return true;
}
