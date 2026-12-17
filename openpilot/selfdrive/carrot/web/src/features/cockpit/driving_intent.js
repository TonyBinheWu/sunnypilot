// One read-only feed for the cockpit's 3D preview and its embedded WebGL view.
export function createDrivingIntent(fetchStatus, now = () => performance.now()) {
  let pending = null, last = null, started = -Infinity;
  function clear() {
    pending?.abort();
    pending = last = null;
    started = -Infinity;
  }
  function update(visible) {
    if (!visible) { clear(); return; }
    if (pending || now() - started < 200) return;
    const request = new AbortController(), at = now();
    pending = request;
    started = at;
    const timeout = setTimeout(() => request.abort(), 750);
    fetchStatus('/api/planner/status?display=1', {cache: 'no-store', signal: request.signal})
      .then(response => response.ok ? response.json() : null)
      .then(data => {
        if (pending === request) last = data && !request.signal.aborted ? {data, at} : null;
      }).catch(() => { if (pending === request) last = null; })
      .finally(() => { clearTimeout(timeout); if (pending === request) pending = null; });
  }
  function read() {
    if (!last) return null;
    const age = now() - last.at;
    if (age < 0 || age >= 500) return null;
    const data = last.data;
    let current=age < data.cornerTtlMs ? data : {...data, corners: [], parkingSectors: []};
    if(data.sceneObjects && !(age < data.sceneTtlMs))current={...current,sceneObjects:[]};
    if(Array.isArray(data.radarSceneObjects)){
      const linked=data.radarSceneObjects.filter(row=>Array.isArray(row)&&age<row[5]);
      current={...current,sceneObjects:[...linked,...(current.sceneObjects||[])]};
    }
    if(data.signalHeads && !(age < data.signalTtlMs))current={...current,signalHeads:[]};
    if(data.signalHint && !(age < data.signalHintTtlMs))current={...current,signalHint:null};
    return current;
  }
  return {update, read, clear};
}

export function intentText(data, showSignals=true) {
  if (!data) return '';
  const nav = data.navigation;
  const distance = nav?.[1];
  const turn = nav && Number.isFinite(distance) ?
    `${nav[0]} · ${distance < 1000 ? distance + ' m' : (distance / 1000).toFixed(1) + ' km'}` : '';
  // A single bearing has no measured depth. Show its direction in the HUD.
  const heads = (showSignals && data.signalHeads || []).filter(row => Array.isArray(row) && ['bearing','image'].includes(row[0]));
  const lamps = heads.map(([reference,x,,,color]) => {
    const offset = reference === 'image' ? x-.5 : x;
    const arrow = offset < -.08 ? '↖' : offset > .08 ? '↗' : '↑';
    const lamp = {red:'🔴',yellow:'🟡',green:'🟢',unknown:'🚦'}[color];
    return lamp ? arrow + lamp : '';
  });
  return [turn, data.lane, data.reason, lamps.filter(Boolean).join(' ')].filter(Boolean).join('\n');
}

export function intentInstruments(data, unit) {
  const speed = value => Number.isFinite(value) ? Math.round(value * (unit === 'mph' ? .621371 : 1)) : null;
  return {speed: speed(data?.speedKph), setSpeed: speed(data?.cruiseKph), speedLimit: speed(data?.limitKph)};
}
