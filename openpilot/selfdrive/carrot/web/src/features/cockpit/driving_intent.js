// One read-only feed for the cockpit's 3D preview and its embedded WebGL view.
import {readSeen} from './reverse_view.js';
/** No vehicle turns this far between two pictures (rad): its direction was a mistake and is replaced at once. */
export const FLIP = 1.3;
export function createDrivingIntent(fetchStatus, now = () => performance.now()) {
  let pending = null, last = null, started = -Infinity, lights = null, flowing = {on: false, at: -Infinity};
  const turn = angle => Math.atan2(Math.sin(angle), Math.cos(angle));
  // The directions of the vehicles arrive five times a second, turn smoothly from one to the next.
  function headings(sample, age) {
    return (Array.isArray(sample?.data.headings) ? sample.data.headings : []).filter(row => Array.isArray(row) && row.slice(0, 3).every(Number.isFinite))
      .slice(0, 96).map(([x, y, angle, id]) => {
        const before = sample.before?.get(id);
        return [x, y, before === undefined || Math.abs(turn(angle - before)) > FLIP ? angle : turn(before + turn(angle - before) * Math.min(1, Math.max(0, age / 250))), id];
      });
  }
  function clear() {
    pending?.abort();
    pending = last = lights = null;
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
        if (pending !== request) return;
        const shown = last ? new Map(headings(last, now() - last.received).map(row => [row[3], row[2]])) : null;
        last = data && !request.signal.aborted ? {data, at, received: now(), before: shown} : null;
        if (last) lights = {data, at};
        if (last) flowing = {on: data.rainbow === true, at: last.received};
      }).catch(() => { if (pending === request) last = null; })
      .finally(() => { clearTimeout(timeout); if (pending === request) pending = null; });
  }
  function read() {
    if (!last) return null;
    const age = now() - last.at;
    if (age < 0 || age >= 500) return null;
    const data = last.data;
    let current=age < data.cornerTtlMs ? data : {...data, corners: [], headings: [], parkingSectors: []};
    if(current.headings?.length)current={...current,headings:headings(last,now()-last.received)};
    if(data.sceneObjects && !(age < data.sceneTtlMs))current={...current,sceneObjects:[]};
    if(Array.isArray(data.radarSceneObjects)){
      const linked=data.radarSceneObjects.filter(row=>Array.isArray(row)&&age<row[5]);
      current={...current,sceneObjects:[...linked,...(current.sceneObjects||[])]};
    }
    if(data.signalHeads && !(age < data.signalTtlMs))current={...current,signalHeads:[]};
    if(data.signalHint && !(age < data.signalHintTtlMs))current={...current,signalHint:null};
    return current;
  }
  /** Whether the path flows in rainbow colors. A late answer does not change its color. */
  const rainbow = () => flowing.on && now() - flowing.at < 3000;
  /** The traffic lights as the device keeps them. They stay through a late answer, the ones on the road come nearer meanwhile. */
  function signals() {
    const age = lights ? now() - lights.at : Infinity;
    if (!(age >= 0 && age < 2500)) return {signalHeads: [], signalHint: null, signalLamp: null, signalDistance: null};
    const {signalHeads, signalHint, signalLamp, signalDistance, speedKph} = lights.data, driven = Number.isFinite(speedKph) ? speedKph / 3.6 * age / 1000 : 0;
    return {signalHeads: (Array.isArray(signalHeads) ? signalHeads : []).filter(row => Array.isArray(row))
      .map(row => Number.isFinite(row[0]) ? [row[0] - driven, ...row.slice(1)] : row),
      signalHint: signalHint ?? null, signalLamp: signalLamp ?? null,
      signalDistance: Number.isFinite(signalDistance) && signalDistance > driven ? signalDistance - driven : null};
  }
  /** What the map tells about our road, moved on in the same way. */
  function facts() {
    const age = lights ? now() - lights.at : Infinity, row = lights?.data?.mapFacts;
    if (!(age >= 0 && age < 2500) || !row || typeof row !== 'object') return null;
    const driven = Number.isFinite(lights.data.speedKph) ? lights.data.speedKph / 3.6 * age / 1000 : 0, {hint, bridge, zebras, limit, sides} = row;
    return {limit: Number.isFinite(limit) ? limit : null, sides: Array.isArray(sides) ? sides : [],
      hint: hint && Number.isFinite(hint.distance) ? {...hint, distance: Math.max(0, hint.distance - driven)} : null,
      zebras: (Array.isArray(zebras) ? zebras : []).filter(Number.isFinite).map(z => z - driven),
      bridge: Array.isArray(bridge) && bridge.length === 5 && bridge.every(Number.isFinite) ? [bridge[0] - driven, bridge[1] - driven, ...bridge.slice(2)] : null};
  }
  /** Painted parking spaces of the device, moved on with our own speed between two answers. */
  function spaces() {
    const age = lights ? now() - lights.at : Infinity;
    if (!(age >= 0 && age < 2500) || !Array.isArray(lights.data.parkingSpaces)) return [];
    const driven = Number.isFinite(lights.data.speedKph) ? (lights.data.reversing ? -1 : 1) * lights.data.speedKph / 3.6 * Math.min(age, 600) / 1000 : 0;
    return lights.data.parkingSpaces.slice(0, 24).filter(row => Array.isArray(row?.[1]) && row[1].length === 4 && row[1].every(p => Array.isArray(p) && p.every(Number.isFinite)))
      .map(([id, corners, state, vehicle]) => ({id, state: ['marked', 'taken', 'nearest', 'free'][state] || 'marked',
        ...(typeof vehicle?.[0] === 'string' && Number.isFinite(vehicle[1]) ? {vehicle: {kind: vehicle[0], heading: vehicle[1]}} : {}), corners: corners.map(([x, y]) => [x - driven, y])}));
  }
  /** What the cameras of the device have seen of the ground, moved on in the same way, and how this car steers. */
  let known = null, bits = null;
  function reversing() {
    const age = lights ? now() - lights.at : Infinity;
    if (!(age >= 0 && age < 2500)) return {seen: null, steering: null};
    const {parkingSeen, speedKph, steering} = lights.data;
    if (parkingSeen?.bits !== bits) { bits = parkingSeen?.bits; known = readSeen(parkingSeen); }
    const pose = parkingSeen?.pose;
    if (!known || !Array.isArray(pose) || pose.length !== 3 || !pose.every(Number.isFinite)) return {seen: null, steering: steering ?? null};
    const driven = Number.isFinite(speedKph) ? (lights.data.reversing ? -1 : 1) * speedKph / 3.6 * Math.min(age, 600) / 1000 : 0;
    return {seen: {cells: known.cells, pose: [pose[0] + driven * Math.cos(pose[2]), pose[1] + driven * Math.sin(pose[2]), pose[2]]}, steering: steering ?? null};
  }
  /** The car's own parking sensors, six levels from 0 to 3. Null when they are off or the answer is late: then nothing is known. */
  function zones() {
    const age = lights ? now() - lights.at : Infinity, row = lights?.data?.parkingZones;
    return age >= 0 && age < 800 && Array.isArray(row) && row.length === 6 && row.every(v => Number.isInteger(v) && v >= 0 && v <= 3) ? row : null;
  }
  /** What is very close around our car: {zones: six levels, null where nothing is shown, or null, sides: [left, right]}. Null when the answer is late. */
  function near() {
    const age = lights ? now() - lights.at : Infinity, value = lights?.data?.nearCar;
    if (!(age >= 0 && age < 800) || !Array.isArray(value) || value.length !== 2 || !Array.isArray(value[1]) || value[1].length !== 2) return null;
    const zones = Array.isArray(value[0]) && value[0].length === 6 && value[0].every(v => v === null || Number.isInteger(v) && v >= 0 && v <= 3) ? value[0] : null;
    return {zones, sides: value[1].map(v => v === true)};
  }
  /** Painted lines that the camera saw: [guide, colour, from, to, to the right of the guide], moved on with our speed. */
  function paint() {
    const age = lights ? now() - lights.at : Infinity, rows = lights?.data?.roadPaint;
    if (!(age >= 0 && age < 1500) || !Array.isArray(rows)) return [];
    const driven = Number.isFinite(lights.data.speedKph) ? lights.data.speedKph / 3.6 * age / 1000 : 0;
    return rows.slice(0, 48).filter(r => Array.isArray(r) && r.length === 5 && r.every(Number.isFinite) && Number.isInteger(r[0]) && r[0] >= 0 && r[0] < 6 && [0, 1, 2].includes(r[1]))
      .map(([guide, color, from, to, aside]) => [guide, color, from - driven, to - driven, aside]);
  }
  /** The steps into a parking space, null when the answer is late. */
  function guide() {
    const age = lights ? now() - lights.at : Infinity;
    return age >= 0 && age < 1200 ? lights.data.parkingGuide ?? null : null;
  }
  return {update, read, clear, rainbow, signals, spaces, facts, reversing, zones, near, guide, paint};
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
