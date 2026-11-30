import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { createPreviewMap } from '../previews/model-y/map/map.js';

const frame = () => new Promise(resolve => setImmediate(resolve));
async function painted() { await frame(); await frame(); await frame(); }
const noop = () => {};

function scene(t, getTile) {
  const canvases = [];
  // Draw calls are immaterial here. Canvas backing dimensions, request
  // cancellation, tile parsing and DOM ownership use the production code.
  const ctx = new Proxy({}, { get: () => noop });
  class Element extends EventTarget {
    style = {};
    children = [];
    append(...nodes) { this.children.push(...nodes); }
    setAttribute() {}
    remove() { this.removed = true; }
    closest() { return null; }
    getContext() { return ctx; }
    getBoundingClientRect() { return {width: 390, height: 270, left: 0, top: 0}; }
  }
  const globals = {
    document: {createElement(tag) {
      const node = new Element();
      if (tag === 'canvas') canvases.push(node);
      return node;
    }},
    window: {devicePixelRatio: 1}, getComputedStyle: () => ({position: 'relative'}),
    requestAnimationFrame: cb => setImmediate(cb), cancelAnimationFrame: clearImmediate,
    ResizeObserver: class { observe() {} disconnect() {} }, Path2D: class {},
    fetch: async (source, options) => {
      if (source.pathname.endsWith('xinyi.json')) return {ok: true, json: () => JSON.parse(readFileSync(source))};
      return getTile(source, options);
    },
  };
  for (const [key, val] of Object.entries(globals)) {
    const old = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, {value: val, writable: true, configurable: true});
    t.after(() => old ? Object.defineProperty(globalThis, key, old) : Reflect.deleteProperty(globalThis, key));
  }
  const host = new Element();
  return {host, canvases, map: createPreviewMap(host)};
}

test('load only visible tiles, retry the missing tile and cap the playback crop', async t => {
  const requests = [];
  const {host, canvases, map} = scene(t, source => {
    requests.push(source.href);
    if (requests.length === 1) return {ok: true, json: () => ({broken: false})};
    return {ok: true, json: () => JSON.parse(readFileSync(source))};
  });
  assert.equal(await map.ready, false);
  const retry = host.children.find(el => el.type === 'button');
  assert.equal(retry.hidden, false);
  const initial = requests.slice();
  assert.ok(initial.length > 0 && initial.length < 12);
  assert.equal(new Set(initial).size, initial.length);
  retry.dispatchEvent(new Event('click'));
  await painted();
  assert.deepEqual(requests, [...initial, initial[0]]);
  assert.equal(retry.hidden, true);
  assert.equal(canvases.length, 1);
  map.setProgress(.25); await painted();
  const crop = canvases.at(-1);
  assert.equal(canvases.length, 2);
  assert.ok(crop.width > 0 && crop.height > 0 && crop.width * crop.height < 390 * 270);
  map.setProgress(.65); await painted();
  assert.equal(canvases.length, 2);
  map.setProgress(1); await painted();
  assert.equal(crop.width * crop.height, 0);
  map.destroy();
  assert.ok(canvases.every(c => c.width * c.height === 0));
  assert.ok(host.children.every(el => el.removed));
});

test('destroy cancels in-flight tiles and discards late replies', async t => {
  const pending = [];
  const {map, host} = scene(t, (source, {signal}) => new Promise(resolve => pending.push({signal, resolve})));
  await painted();
  assert.ok(pending.length > 0);
  map.destroy();
  assert.equal(await map.ready, false);
  let parsed = 0;
  for (const {signal, resolve} of pending) {
    assert.equal(signal.aborted, true);
    resolve({ok: true, json: () => { parsed++; return {minor: 'M0 0'}; }});
  }
  await painted();
  assert.equal(parsed, 0);
  assert.ok(host.children.every(el => el.removed));
});
