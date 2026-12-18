import assert from 'node:assert/strict';
import test from 'node:test';
import { renderLibrary } from '../src/features/tools/model_library.js';
import { appendDownloads } from '../src/features/tools/model_downloads.js';
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.events = {}; this.style = {}; this.attributes = {}; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  setAttribute(k, v) { this.attributes[k] = v; }
  removeAttribute(k) { delete this.attributes[k]; }
  addEventListener(name, callback) { this.events[name] = callback; }
  querySelector(tag) { return this.children.find(e => e.tag === tag) || this.children.map(e => e.querySelector?.(tag)).find(Boolean); }
  querySelectorAll(tag) { return this.children.flatMap(e => [...(e.tag === tag ? [e] : []), ...e.querySelectorAll(tag)]); }
}
const data = { effective: 'n16', selected: 'flip-flop', reboot_required: true, models: [
  { id: 'n16', name: 'N16 Nav', noo: true, hidden: false, protected: true, egpu_bytes: 100, jetson_bytes: null },
  { id: 'flip-flop', name: 'Flip Flop', noo: false, hidden: false, protected: true, egpu_bytes: 200, jetson_bytes: 300 },
] };

test('download drawer confirms the named local package, disables protected rows and refreshes after removal', async t => {
  const old = {document: globalThis.document, postJson: globalThis.postJson, getJson: globalThis.getJson, appConfirm: globalThis.appConfirm};
  t.after(() => Object.assign(globalThis, old));
  globalThis.document = {createElement: tag => new Element(tag)};
  const root = new Element('section'), requests = [];
  const rows = [{id:'active', names:['Active'], bytes:1024, protected:true},
                {id:'sp', names:['SP', 'SP variant'], bytes:1048576, protected:false}];
  globalThis.getJson = async url => { assert.equal(url, '/api/driving-models/downloads'); return {models:[...rows]}; };
  let confirm = false;
  globalThis.appConfirm = async prompt => { assert.match(prompt, /SP \/ SP variant/); return confirm; };
  globalThis.postJson = async (url, body) => { requests.push([url, body]); rows.pop(); };
  appendDownloads(root, true);
  const drawer = root.querySelector('details');
  drawer.open = true;
  await drawer.events.toggle();
  assert.equal(drawer.querySelectorAll('button')[0].disabled, true);
  await drawer.querySelectorAll('button')[1].events.click();
  assert.deepEqual(requests, []);
  confirm = true;
  await drawer.querySelectorAll('button')[1].events.click();
  assert.deepEqual(requests, [['/api/driving-models/downloads/remove', {model:'sp'}]]);
  assert.equal(drawer.querySelectorAll('button').length, 1);
});

test('shared tools render both model catalogs without an eGPU and submit the selected device field', async t => {
  const old = {document: globalThis.document, postJson: globalThis.postJson, getJson: globalThis.getJson};
  t.after(() => Object.assign(globalThis, old));
  const root = new Element('section');
  globalThis.document = {getElementById: () => root, createElement: tag => new Element(tag)};
  const choices = [
    ['cd210', 'CD210', 'small', 'carrot-wip'], ['sunny-s', 'SP small', 'small', 'sunnypilot'],
    ['scarab', 'Scarab', 'small', 'comma.ai'], ['springbok', 'Springbok', 'large', 'comma.ai'],
    ['n16', 'N16', 'large', 'carrot-wip'], ['lat2v', 'lat2v (Nvidia)', 'large', 'carrot-wip'],
    ['alpamayo-2-edge-c4-r2', 'Alpamayo 2 Edge C4 r2 (Dual, Experimental)', 'large', 'carrot-wip'],
    ['alpamayo-2-edge-c4', 'Alpamayo 2 Edge C4 (Dual, Experimental)', 'large', 'carrot-wip'],
    ['sunny-b', 'SP large', 'large', 'sunnypilot'], ['sunny-r2', 'lat2v-2(Nvidia)', 'large', 'sunnypilot', 'sunny-b'],
  ];
  let loads = 0;
  globalThis.getJson = async url => {
    assert.equal(url, '/api/driving-models/catalog');
    loads++;
    return {models: choices.map(([id, name, size, source, source_model]) => ({id, name, size, source, source_model}))};
  };
  const calls = [];
  globalThis.postJson = async (url, body) => { calls.push([url, body]); return {ok: true}; };
  const boot = {small: 'cd210', large: 'n16', primary: 'auto'};
  const selector = {boot, next: {...boot, small: 'sunny-s'}, offroad: true, scene: -1, job: {}};
  await renderLibrary({...data, selector});
  const [small, large, primary, scene] = root.querySelectorAll('select');
  assert.deepEqual([small.value, large.value, primary.value, scene.value], ['sunny-s', 'n16', 'auto', -1]);
  assert.deepEqual(small.children.map(e => e.label), ['carrot-wip (1)', 'sunnypilot (1)', 'comma.ai (1)']);
  assert.deepEqual(large.children.map(e => e.children[0].value), ['n16', 'sunny-b', 'springbok']);
  assert.ok(root.children.every(e => !e.textContent?.includes('PhysicalAI-reason-VLA')));
  assert.equal(root.querySelectorAll('option').find(e => e.value === 'sunny-r2').textContent, 'lat2v-2(Nvidia)');
  assert.deepEqual(root.querySelectorAll('select').map(e => e.dataset.field), ['small', 'large', 'primary', 'scene']);
  scene.value = '2';
  await scene.events.change();
  assert.deepEqual(calls, [['/api/driving-models/selection', {field: 'scene', value: 2}]]);
  async function progress(received, total, phase = 'downloading') {
    await renderLibrary({...data, selector: {...selector, job: {state: 'preparing', model: 'sunny-b', progress: {phase, file: 'model.pkl', received, total}}}});
  }
  await progress(1048576, 4194304);
  const track = root.querySelectorAll('div').find(e => e.attributes.role === 'progressbar');
  const selected = root.querySelector('select');
  assert.equal(track.attributes['aria-valuenow'], '25');
  await progress(2097152, 4194304);
  assert.equal(track.attributes['aria-valuenow'], '50');
  assert.equal(root.querySelector('select'), selected);
  await progress(2097152, null);
  assert.equal(track.attributes['aria-valuenow'], undefined);
  assert.match(root.querySelectorAll('small').at(-1).textContent, /2 MiB received/);
  await progress(4194304, 4194304, 'verifying');
  assert.equal(root.querySelectorAll('small').at(-1).hidden, true);
  await renderLibrary({...data, selector: {...selector, offroad: false}});
  assert.ok(root.querySelectorAll('select').every(e => e.disabled));
  const failed = {state: 'failed', model: 'lat2v', park_block: 'forced_offroad'};
  await renderLibrary({...data, selector: {...selector, lat2v_park_block: 'forced_offroad', job: failed}});
  assert.ok(root.querySelectorAll('option').find(e => e.value === 'lat2v').disabled);
  assert.match(root.querySelectorAll('p').map(e => e.textContent).join(' '), /Waiting for confirmed Park/);
  assert.ok(root.querySelector('button').disabled);
  await renderLibrary({...data, selector: {...selector, lat2v_park_block: null, job: failed}});
  assert.ok(!root.querySelectorAll('option').find(e => e.value === 'lat2v').disabled);
  assert.doesNotMatch(root.querySelectorAll('p').map(e => e.textContent).join(' '), /Waiting for confirmed Park/);
  assert.equal(root.querySelector('select').dataset.field, 'small');
  assert.equal(root.querySelectorAll('select').find(e => e.dataset.field === 'large').value, 'n16');
  await root.querySelector('button').events.click();
  assert.deepEqual(calls.at(-1), ['/api/driving-models/selection', {field: 'large', value: 'lat2v'}]);
  async function showInstall(job, extra = {}) {
    await renderLibrary({...data, selector: {...selector, lat2v_supported: true, lat2v_install: job, ...extra}});
  }
  const paragraphs = () => root.querySelectorAll('p').map(e => e.textContent).join(' ');
  const edge = 'alpamayo-2-edge-c4';
  await showInstall({}, {edge_shadow_only: true, boot: {...selector.boot, large: edge}});
  assert.match(paragraphs(), /Evaluation only.*parked replay/);
  await showInstall({model: edge, state: 'failed'});
  assert.equal(root.querySelectorAll('select').find(e => e.dataset.field === 'large').value, edge);
  assert.match(paragraphs(), /Alpamayo 2 Edge C4 .*Verification failed/);
  await root.querySelector('button').events.click();
  assert.deepEqual(calls.at(-1), ['/api/driving-models/selection', {field: 'large', value: edge}]);
  const r2 = 'alpamayo-2-edge-c4-r2';
  await showInstall({model: r2, state: 'failed'});
  assert.equal(root.querySelectorAll('select').find(e => e.dataset.field === 'large').value, r2);
  assert.match(paragraphs(), /Alpamayo 2 Edge C4 r2 .*Verification failed/);
  await root.querySelector('button').events.click();
  assert.deepEqual(calls.at(-1), ['/api/driving-models/selection', {field: 'large', value: r2}]);
  await showInstall({}, {lat2v_supported: false});
  assert.ok(root.querySelectorAll('option').find(e => e.value === r2).disabled);
  assert.ok(root.querySelectorAll('option').find(e => e.value === edge).disabled);
  const live = {source: 'usbGpu', id: 'sunny-b'};
  await showInstall({}, {offroad: false, runtime: {source: 'usbGpu', id: 'lat2v'}});
  const onroadSelect = root.querySelector('select');
  assert.match(paragraphs(), /Boot configuration.*N16/);
  assert.doesNotMatch(paragraphs(), /Model producing driving predictions|lat2v \(Nvidia\) · USB eGPU/);
  await showInstall({}, {offroad: false, runtime: live});
  assert.equal(root.querySelector('select'), onroadSelect);
  assert.doesNotMatch(paragraphs(), /SP large · USB eGPU/);
  await showInstall({}, {offroad: false, runtime: {source: 'internal', id: 'cd210'}});
  assert.equal(root.querySelector('select'), onroadSelect);
  assert.doesNotMatch(paragraphs(), /CD210 · Built-in GPU/);
  await showInstall({}, {offroad: false, runtime: live, connection_lost: true});
  assert.doesNotMatch(paragraphs(), /Waiting for a current model output|SP large · USB eGPU/);
  await showInstall({state: 'waiting_offroad', previous_state: 'retry_download', detail: 'Network interrupted'});
  assert.match(paragraphs(), /Last step · Download interrupted · will retry · Network interrupted/);
  await showInstall({state: 'waiting_offroad'}, {lat2v_park_block: 'forced_offroad'});
  assert.ok(!root.querySelectorAll('option').find(e => e.value === 'lat2v').disabled);
  assert.match(paragraphs(), /waiting for ignition off/);
  const pendingTransfer = received => ({state: 'preparing', progress: {phase: 'downloading', file: 'lat2v weights', received, total: 4096}});
  await showInstall(pendingTransfer(1024));
  const gpuTrack = root.querySelectorAll('div').find(e => e.attributes.role === 'progressbar');
  await showInstall(pendingTransfer(2048));
  assert.equal(gpuTrack.attributes['aria-valuenow'], '50');
  await showInstall({state: 'verifying_gpu', progress: {phase: 'installing'}});
  assert.match(paragraphs(), /Verifying on eGPU/);
  assert.ok(!root.querySelectorAll('div').some(e => e.attributes.role === 'progressbar'));
  const scan = {phase: 'verifying', stage: 'scan', completed: 2, count: 7};
  await showInstall({state: 'verifying_gpu', progress: scan});
  assert.match(paragraphs(), /Checking paired recordings 2\/7/);
  await showInstall({state: 'verifying_gpu', progress: {phase: 'verifying', stage: 'warmup'}});
  assert.match(paragraphs(), /Warming up GPU inference/);
  for (const completed of [3, 4]) {
    await showInstall({state: 'verifying_gpu', progress: {phase: 'verifying', stage: 'predict', completed, count: 9}});
    assert.ok(paragraphs().includes('Checking recorded trajectories ' + completed + '/9'));
    assert.doesNotMatch(paragraphs(), /Model producing driving predictions · lat2v/);
  }
  await showInstall({state: 'waiting_offroad', previous_state: 'verifying_gpu', progress: scan});
  assert.match(paragraphs(), /Last step · Verifying on eGPU · Checking paired recordings 2\/7/);
  await showInstall({state: 'waiting_recordings', detail: 'left, right'}, {runtime: live, offroad: false});
  assert.match(paragraphs(), /Waiting for synchronized road and wide-camera recordings · left, right/);
  assert.doesNotMatch(paragraphs(), /SP large · USB eGPU/);
  const diagnostic = root.querySelector('a');
  for (const prefix of ['/', '/api/v1/devices/test/carrot/']) {
    assert.equal(new URL(diagnostic.href, 'https://example.test' + prefix + '?page=tools').pathname,
      prefix + 'api/egpu/model/lat2v/diagnostics');
  }
  assert.equal(diagnostic.download, 'lat2v-diagnostics.json');
  await showInstall({state: 'waiting_egpu'});
  assert.match(paragraphs(), /Downloaded · waiting for powered 5 Gbps Chestnut/);
  assert.match(paragraphs(), /Boot configuration.*N16/);
  const pendingLarge = root.querySelectorAll('select').find(e => e.dataset.field === 'large');
  assert.equal(pendingLarge.value, 'lat2v');
  assert.ok(!pendingLarge.disabled && !root.querySelector('button'));
  pendingLarge.value = 'n16';
  await pendingLarge.events.change();
  assert.deepEqual(calls.at(-1)[1], {field: 'large', value: 'n16'});
  await showInstall({state: 'failed', detail: 'No suitable recordings'});
  assert.match(paragraphs(), /Verification failed · No suitable recordings/);
  assert.ok(!root.querySelector('button').disabled);
  await showInstall({}, {next: {...selector.next, large: 'lat2v'}});
  assert.ok(!root.querySelector('button'));
  assert.match(paragraphs(), /Saved for next boot/);
  await showInstall({}, {lat2v_supported: false});
  assert.ok(root.querySelectorAll('option').find(e => e.value === 'lat2v').disabled);
  assert.equal(loads, 1);
  const sorento = {...selector, boot: {...boot, large: 'sunny-r2'}, next: {...boot, large: 'sunny-r2'}};
  for (const fresh of [false, true, false]) {
    await renderLibrary({...data, selected: 'light-speed-2', jetson_inventory_fresh: fresh, selector: sorento});
    assert.match(paragraphs(), /Boot configuration.*lat2v-2\(Nvidia\) \/ Prefer external large model/);
    assert.equal(paragraphs().includes('Jetson preset · light-speed-2'), fresh);
  }
  for (const offroad of [false, true]) {
    await renderLibrary({...data, selector: {...sorento, missing_large_model: 'sunny-r2', offroad}});
    const restore = root.querySelector('button');
    assert.equal(restore.disabled, !offroad);
    if (offroad) {
      await restore.events.click();
      assert.deepEqual(calls.at(-1), ['/api/driving-models/selection', {field: 'large', value: 'sunny-r2'}]);
    }
  }
});
test('model choice distinguishes current/pending/NOO and preserves in-flight choice across polls', t => {
  const old = globalThis.document;
  t.after(() => { globalThis.document = old; });
  const root = new Element('section');
  globalThis.document = { getElementById: () => root, createElement: tag => new Element(tag) };
  renderLibrary(data);
  const select = root.querySelector('select');
  assert.equal(select.value, 'flip-flop');
  assert.deepEqual(select.children.map(x => x.value), ['n16', 'flip-flop']);
  assert.match(select.children[0].textContent, /NOO supported/);
  assert.match(select.children[1].textContent, /NOO not supported/);
  assert.match(root.children.find(x => x.textContent?.startsWith('This boot')).textContent, /N16/);
  assert.equal(root.querySelector('button'), undefined);
  assert.equal(root.children.some(x => x.className === 'model-library__row'), false);
  select.value = 'n16';
  select.disabled = true;
  renderLibrary({ ...data, jetson_inventory_fresh: true });
  assert.equal(root.querySelector('select').value, 'n16');
  renderLibrary(data, true);
  assert.equal(root.querySelector('select').value, 'flip-flop');
});

test('selection alone saves next boot and exposes no deletion action', async t => {
  const old = { document: globalThis.document, postJson: globalThis.postJson };
  t.after(() => Object.assign(globalThis, old));
  const root = new Element('section');
  globalThis.document = { getElementById: () => root, createElement: tag => new Element(tag) };
  const calls = [];
  globalThis.postJson = async (url, body) => { calls.push({url, body}); return {library: {...data, selected: body.model}}; };
  renderLibrary(data, true);
  const select = root.querySelector('select');
  select.value = 'n16';
  await select.events.change();
  assert.deepEqual(calls, [{url: '/api/egpu/model/library', body: {action:'select',model:'n16'}}]);
  assert.equal(root.querySelector('button'), undefined);
  assert.equal(root.querySelector('select').value, 'n16');
});

test('failed selection restores the saved choice', async t => {
  const old = { document: globalThis.document, postJson: globalThis.postJson };
  t.after(() => Object.assign(globalThis, old));
  const root = new Element('section');
  globalThis.document = { getElementById: () => root, createElement: tag => new Element(tag) };
  globalThis.postJson = async () => { throw new Error('offline'); };
  renderLibrary(data, true);
  const select = root.querySelector('select');
  select.value = 'n16';
  await select.events.change();
  assert.equal(root.querySelector('select').value, 'flip-flop');
  assert.ok(!root.querySelector('select').disabled);
});
