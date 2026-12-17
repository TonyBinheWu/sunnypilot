// Display only. Keep in sync with ui/onroad/lane_change_path.py.
const smooth = t => t*t*t*(10 + t*(6*t - 15));

function validLine(line) {
  const {x, y} = line || {};
  return Array.isArray(x) && Array.isArray(y) && x.length >= 2 && x.length === y.length &&
    x[0] <= 3 && x.at(-1) >= 25 && y.every(Number.isFinite) &&
    x.every((v,i) => Number.isFinite(v) && (!i || v > x[i-1]));
}

function sample({x, y}, at) {
  if (at <= x[0]) return y[0];
  for (let i = 1; i < x.length; ++i) {
    if (at <= x[i]) return y[i-1] + (y[i]-y[i-1]) * (at-x[i-1]) / (x[i]-x[i-1]);
  }
  return y.at(-1);
}

export function createLaneChangePath() {
  let side = 0, frame = null, start = null, finish = null, center = null, matched = null;
  let lastModel, lastSource, lastResult;

  function project(model, path) {
    const phase = model?.meta?.laneChangeState, direction = model?.meta?.laneChangeDirection;
    const sign = direction === 'left' || direction === 1 ? -1 : direction === 'right' || direction === 2 ? 1 : 0;
    const finishing = phase === 'laneChangeFinishing' || phase === 3;
    const id = Number.isSafeInteger(model?.frameId) ? model.frameId : null;
    if (!sign || !(finishing || phase === 'laneChangeStarting' || phase === 2)) {
      side = 0;
      frame = id;
      return path;
    }
    const gap = id != null && frame != null ? id-frame : 0;
    if (side !== sign || gap < 0 || gap > 20) {
      center = finish = matched = null;
      start = !side && gap > 0 && gap <= 20 ? id : null;
    }
    side = sign;
    frame = id;
    finish = finishing ? finish ?? id : null;

    const {x,y} = path || {};
    const {laneLines:lines, laneLineProbs:probs, laneLineStds:stds} = model;
    if (!(lines?.length >= 4) || !Array.isArray(x) || !Array.isArray(y) || x.length < 3 || x.length !== y.length ||
        !y.every(Number.isFinite) || !x.every((v,i) => Number.isFinite(v) && (!i || v >= x[i-1]))) return path;

    // Follow the same physical lane when the crossed stripe changes slots.
    const adjacent = sign < 0 ? 0 : 2;
    const middle = i => (lines[i]?.y?.[0] + lines[i+1]?.y?.[0]) / 2;
    const inner = middle(1), outer = middle(adjacent);
    const useInner = center == null ? finishing || sign*inner > .8 : Math.abs(inner-center) < Math.abs(outer-center);
    let index = useInner ? 1 : adjacent, next = useInner ? inner : outer;
    // During slot reassignment both inner lines can slide together for 1-3
    // frames. Retain only the near offset and use this frame's road curvature.
    const swapping = matched != null && id != null && id-matched <= 3 &&
      sign*center > .8 && sign*center < 2.6 && Math.abs(next-center) > .6 &&
      stds?.[1] > .7 && stds?.[2] > .7;
    if (swapping) { index = 1; next = center; }
    if (!Number.isFinite(next) || Math.abs(next) > 5 || (center != null && Math.abs(next-center) > 1.5)) return path;
    for (const i of [index, index+1]) {
      // Lane probabilities can be suppressed during an active change.
      if (!((probs?.[i] > .3 && probs[i] <= 1) || (stds?.[i] > 0 && stds[i] <= .5)) || !validLine(lines[i])) return path;
    }
    const left = lines[index], right = lines[index+1];
    const end = Math.min(100, left.x.at(-1), right.x.at(-1), x.at(-1));
    if (end < 12) return path;
    for (const at of [3, Math.min(15,end), Math.min(30,end)]) {
      const width = sample(right,at) - sample(left,at);
      if (width < 2.4 || width > 4.8) return path;
    }
    const offset = swapping ? next-inner : 0;
    const edgeIndex = sign < 0 ? 0 : 1;
    const edge = model.roadEdges?.[edgeIndex], std = model.roadEdgeStds?.[edgeIndex];
    if (std >= 0 && std < .5 && validLine(edge)) {
      for (const at of [3, Math.min(25,end)]) {
        const mid = (sample(left,at) + sample(right,at)) / 2 + offset;
        if (sign*(sample(edge,at)-mid) < .9) return path;
      }
    }
    center = next;
    if (!swapping) matched = id;
    const gain = (start == null || id == null ? 1 : smooth(Math.min(1,(id-start+1)/12))) *
      (finish == null || id == null ? 1 : 1-smooth(Math.min(1,(id-finish)/16)));
    if (gain <= 0) return path;

    // Quintic easing joins both tangents without shifting an already curved
    // planner path by an extra lane. Keep the original x, z and camera frame.
    const span = 19 + 3.5*Math.abs(center);
    const tail = sample(path,end);
    return {...path, laneChangeFrame:id ?? 0, y:y.map((value,i) => {
      const at = Math.min(x[i],end);
      const target = (sample(left,at) + sample(right,at)) / 2 + offset;
      const t = Math.max(0,Math.min(1,(at-2)/span));
      return value + gain*smooth(t)*(target - (x[i] > end ? tail : value));
    })};
  }

  return (model, path = model?.position) => {
    if (model && model === lastModel && frame === model.frameId && path === lastSource) return lastResult;
    lastModel = model;
    lastSource = path;
    lastResult = project(model,path);
    return lastResult;
  };
}
