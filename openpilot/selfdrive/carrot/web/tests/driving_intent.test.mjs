import test from 'node:test';
import assert from 'node:assert/strict';
import {createDrivingIntent, intentInstruments, intentText} from '../src/features/cockpit/driving_intent.js';
import {cockpitHudPayload, compactInstruments, createCockpitState} from '../src/features/cockpit/state.js';
import {cockpitTraffic} from '../src/features/cockpit/traffic.js';
import {sceneProjection} from '../src/features/cockpit/scene_camera.js';
import {sceneTargets} from '../src/features/drive/contents/vision/hud/scene_3d.js';

const nextTick = () => new Promise(resolve => setImmediate(resolve));
const example = {navigation: ['導航建議靠右', 120], lane: '等待左側車輛通過', reason: '跟隨前車',
  speedKph: 72., cruiseKph: 110., limitKph: 90., cornerTtlMs: 150, parkingSectors: ['left'], corners: [[0,-3], [-8,3], [16,0]]};

test('navigation, the active maneuver and the governing speed reason remain distinct', () => {
  assert.equal(intentText(example), '導航建議靠右 · 120 m\n等待左側車輛通過\n跟隨前車');
  assert.equal(intentText({...example, navigation: ['導航建議直行', 1200], lane: '正在向左換道', reason: ''}),
    '導航建議直行 · 1.2 km\n正在向左換道');
  assert.equal(intentText({}), '');
  assert.deepEqual(intentInstruments(example, 'mph'), {speed: 45, setSpeed: 68, speedLimit: 56});
  assert.deepEqual(intentInstruments({}, 'km/h'), {speed: null, setSpeed: null, speedLimit: null});
});

test('one outstanding display request, with independent track expiry and disconnect invalidation', async () => {
  let now = 1000;
  const requests = [];
  const feed = createDrivingIntent((path, options) => new Promise(resolve => requests.push({path, options, resolve})), () => now);
  feed.update(false);
  assert.equal(requests.length, 0);
  feed.update(true);
  feed.update(true);
  assert.equal(requests.length, 1);
  assert.equal(requests[0].path, '/api/planner/status?display=1');
  requests[0].resolve({ok: true, json: async () => example});
  await nextTick();
  assert.deepEqual(feed.read(), example);
  now += 151;
  assert.deepEqual(feed.read().corners, []);
  assert.deepEqual(feed.read().parkingSectors, []);
  assert.equal(feed.read().lane, example.lane);
  feed.update(true);
  assert.equal(requests.length, 1);
  now += 49;
  feed.update(true);
  assert.equal(requests.length, 2);
  feed.update(false);
  assert.equal(requests[1].options.signal.aborted, true);
  requests[1].resolve({ok: true, json: async () => example});
  await nextTick();
  assert.equal(feed.read(), null);
  feed.update(true);
  now += 501;
  requests[2].resolve({ok: true, json: async () => example});
  await nextTick();
  assert.equal(feed.read(), null);
  feed.update(true);
  requests[3].resolve({ok: false});
  await nextTick();
  assert.equal(feed.read(), null);
});

test('embedded HUD never substitutes the Carrot default limit for a missing sign', () => {
  const state = createCockpitState(() => 0);
  state.accept({service: 'carState', sequence: 1, decoded: {vCruiseCluster: 115, vEgoCluster: 18}});
  state.accept({service: 'carrotMan', sequence: 1, decoded: {nRoadLimitSpeed: 30}});
  const normal = cockpitHudPayload(state, true, null, example);
  assert.deepEqual([normal.vEgoKph, normal.speedLimitKph, normal.vSetKph], [72, 90, 110]);
  assert.equal(cockpitHudPayload(state, true, null, {...example, limitKph: null}).speedLimitKph, null);
  assert.equal(cockpitHudPayload(state, true, null, null).vSetKph, null);
  assert.deepEqual(compactInstruments(state, 30), {speedKph: 64.8, cruiseKph: 115});
  assert.deepEqual(compactInstruments(state, 550), {speedKph: null, cruiseKph: null});
  state.accept({service: 'carState', sequence: 2, decoded: {vEgoCluster: 18, canValid: false}});
  assert.deepEqual(compactInstruments(state, 30), {speedKph: null, cruiseKph: null});
});

test('live cruise ceiling follows both directions without mixing in vehicle speed', () => {
  let now = 0;
  const state = createCockpitState(() => now);
  for (const [sequence, ceiling] of [50, 60, 70, 60, 50, 255, 0, -1].entries()) {
    now += 500;
    state.accept({service: 'carState', sequence, decoded: {canValid: true, vEgoCluster: 10, vCruiseCluster: ceiling}});
    const display = intentInstruments(compactInstruments(state, now), 'km/h');
    assert.equal(display.speed, 36);
    assert.equal(display.setSpeed, ceiling > 0 && ceiling < 255 ? ceiling : null);
  }
});

test('observed corner positions deduplicate against leads and remain visible alongside and behind', () => {
  const radar = {leadOne: {status: true, radar: true, dRel: 16.5, yRel: .2}};
  const model = {leadsV3: [{prob: .8, x: [16], y: [0]}]};
  const car = {canValid: true, leftBlindspot: true, rightBlindspot: true};
  const stamp = {carState: 1000, modelV2: 1000, radarState: 1000};
  const tracks = cockpitTraffic(model, radar, stamp, 1050, [], car, example.corners);
  assert.equal(tracks.length, 3);
  assert.deepEqual(sceneTargets({tracks}), tracks);
  const rearPoints = tracks.filter(p => p.rearRadar);
  assert.deepEqual(rearPoints.map(p => [p.x, p.y]), [[0,-3], [-8,3]]);
  for (const [w,h] of [[536,240], [360,720]]) {
    const project = sceneProjection(w, h, {roadOverview: true, rearPoints});
    for (const p of rearPoints) {
      const [x,y] = project(p.x, p.y, 1);
      assert.ok(x > 0 && x < w && y > 0 && y < h);
    }
  }
  assert.deepEqual(cockpitTraffic(null, null, stamp, 1050, [], car, []), []);
  const sideCar = {id: 'side', kind: 'car', state: 'confirmed', x: -8.3, y: 3.1};
  const matched = cockpitTraffic(null, null, stamp, 1050, [sideCar], car, [[-8, 3]]);
  assert.deepEqual(matched, [{...sideCar, rearRadar: true}]);
});

test('a delayed response cannot revive an expired device classification or signal',async()=>{
  let now=1000;
  const data={sceneObjects:[['person',14,0,null]],sceneTtlMs:140,signalHeads:[[30,1,5,true,'red',.2]],signalTtlMs:75};
  const feed=createDrivingIntent(async()=>({ok:true,json:async()=>data}),()=>now);
  feed.update(true);
  now+=80;
  await nextTick();
  assert.deepEqual(feed.read().sceneObjects,data.sceneObjects);
  assert.deepEqual(feed.read().signalHeads,[]);
  now+=60;
  assert.deepEqual(feed.read().sceneObjects,[]);
});

test('radar-backed classes move, merge on reacquisition and expire on the sensor clock',async()=>{
  let now=1000;
  let data;
  const feed=createDrivingIntent(async()=>({ok:true,json:async()=>data}),()=>now);
  for(const kind of ['motorcycle','person']){
    feed.clear();
    for(const [frame,d] of [18,17,16,15].entries()){
      const linked=[kind,d+1.52,2,null,'frontRadar:42',270,-4];
      data={sceneObjects:[],sceneTtlMs:0,radarSceneObjects:[linked]};
      feed.update(true);
      await nextTick();
      const radar={leadOne:{radarTrackId:42,radar:true,status:true,dRel:d-.1,yRel:-2}};
      const returned=frame===3?[{id:'optical',kind,state:'confirmed',x:d,y:2}]:[];
      const targets=cockpitTraffic(null,radar,{radarState:now},now,returned,null,[],feed.read().sceneObjects);
      assert.deepEqual(targets.map(t=>[t.id,t.kind,t.x]),[['frontRadar:42',kind,d-.1]]);
      now+=210;
    }
    now+=65;
    assert.deepEqual(feed.read().sceneObjects,[]);
  }
});


test('bearing-only lamps show direction without a guessed range or 3D ground object', () => {
  const heads=[['bearing',-.3,.1,true,'red',.2],['image',.7,.3,true,'unknown',.5]];
  assert.equal(intentText({signalHeads:heads}), '↖🔴 ↗🚦');
  assert.deepEqual(cockpitTraffic(null,null,{},100,[],null,[],[],heads),[]);
});

test('vehicles point the way they have driven and turn smoothly between two answers', async () => {
  let now = 1000;
  const requests = [];
  const feed = createDrivingIntent(() => new Promise(resolve => requests.push(resolve)), () => now);
  const answer = async headings => {
    feed.update(true);
    requests.pop()({ok: true, json: async () => ({cornerTtlMs: 350, corners: [[-8, 3]], headings})});
    await nextTick();
  };
  await answer([[-8, 3, 3, 'corner180:1'], [NaN, 0, 1, 'x'], null]);
  assert.deepEqual(feed.read().headings, [[-8, 3, 3, 'corner180:1']]);
  now += 210;
  await answer([[-8, 3, -3, 'corner180:1']]);
  assert.equal(feed.read().headings[0][2], 3);
  now += 125;  // the short way round, through 180 degrees
  assert.ok(Math.abs(Math.abs(feed.read().headings[0][2]) - Math.PI) < .01);
  now += 230;
  assert.equal(feed.read().headings.length, 0);  // expired together with the radar

  const stamps = {radarState: 1000, carState: 1000};
  const radar = {leadOne: {status: true, radar: true, radarTrackId: 5, dRel: 20, yRel: 0}};
  const tracks = cockpitTraffic(null, radar, stamps, 1050, [], {canValid: true}, [[-8, 3]],
    [['person', 12, -3, null], ['car', 40, 3, .2]], [], [[-8.5, 3.1, 1.2, 'a'], [20.4, .1, -.7, 'b'], [10.5, -3, 1, 'c'], [38.5, 3, 1, 'd']]);
  const at = x => tracks.find(t => Math.abs(t.x - x) < .1);
  assert.equal(at(-8).heading, 1.2);
  assert.equal(at(20).heading, -.7);
  assert.equal(at(12 - 1.52).heading, undefined);  // a person has no direction of travel here
  assert.equal(at(40 - 1.52).heading, .2);         // measured by the camera
});

test('the rainbow path keeps its color while an answer is late', async () => {
  let now=1000,data={rainbow:true};
  const feed=createDrivingIntent(async()=>data?{ok:true,json:async()=>data}:{ok:false},()=>now);
  const poll=async()=>{feed.update(true);for(let i=0;i<4;i++)await nextTick();};
  assert.equal(feed.rainbow(),false);
  await poll();assert.equal(feed.rainbow(),true);
  data=null;now+=900;await poll();
  assert.equal(feed.read(),null);assert.equal(feed.rainbow(),true);
  now+=2200;assert.equal(feed.rainbow(),false);
  data={rainbow:true};await poll();assert.equal(feed.rainbow(),true);
  data={rainbow:false};now+=300;await poll();assert.equal(feed.rainbow(),false);
});

test('the traffic light stays through late answers and comes nearer', async () => {
  let now=1000,data={speedKph:36,signalLamp:'red',signalHeads:[[30,1,5,true,'red',.2],['bearing',.1,.1,true,'red',.2]],signalTtlMs:75,signalDistance:30};
  const feed=createDrivingIntent(async()=>data?{ok:true,json:async()=>data}:{ok:false},()=>now);
  const poll=async()=>{feed.update(true);for(let i=0;i<4;i++)await nextTick();};
  assert.deepEqual(feed.signals(),{signalHeads:[],signalHint:null,signalLamp:null,signalDistance:null});
  await poll();data=null;now+=1000;await poll();
  assert.equal(feed.read(),null);
  assert.equal(feed.signals().signalLamp,'red');
  assert.deepEqual(feed.signals().signalHeads.map(row=>row[0]),[20,'bearing']);
  assert.equal(feed.signals().signalDistance,20);
  now+=1600;assert.equal(feed.signals().signalLamp,null);
  data={signalLamp:null,signalHeads:[]};await poll();assert.equal(feed.signals().signalLamp,null);
});

test('a vehicle whose direction was wrong is replaced, not spun round',async()=>{
  let now=1000,angle=0;
  const feed=createDrivingIntent(async()=>({ok:true,json:async()=>({cornerTtlMs:900,headings:[[30,-3,angle,'frontRadar:1']]})}),()=>now);
  const poll=async()=>{feed.update(true);for(let i=0;i<6;i++)await nextTick();};
  await poll();now+=250;angle=.4;await poll();now+=60;
  const small=feed.read().headings[0][2];assert.ok(small>0&&small<.4);
  now+=250;angle=Math.PI;await poll();now+=20;
  assert.equal(feed.read().headings[0][2],Math.PI);
});
