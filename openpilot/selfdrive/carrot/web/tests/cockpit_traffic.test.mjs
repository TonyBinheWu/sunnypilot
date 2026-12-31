import test from 'node:test';
import assert from 'node:assert/strict';
import {cockpitTraffic} from '../src/features/cockpit/traffic.js';
import {sceneTargets} from '../src/features/drive/contents/vision/hud/scene_3d.js';

const lead = (dRel, yRel) => ({status: true, dRel, yRel});
const radar = {leadOne: lead(16, 0), leadsCenter: [lead(16.8, 0.1)],
  leadsLeft: Array.from({length: 9}, (_, i) => lead(20 + i * 10, 3.5)), leadsRight: [lead(25, -3.4)]};
const model = {leadsV3: [{prob: 0.8, x: [16.4], y: [0]}, {prob: 0.6, x: [108], y: [2]}]};
const stamps = {radarState: 10, modelV2: 20};

test('cockpit shows all three lanes, distant targets and one marker per observation', () => {
  const tracks = cockpitTraffic(model, radar, stamps, 25);
  assert.equal(sceneTargets({tracks}).length, 12);
  assert.equal(tracks[0].x, 108);
  assert.equal(tracks.filter(t => t.y === -3.5).length, 9);
  assert.equal(tracks.find(t => t.x === 25).y, 3.4);
});

test('independent stream expiry, withdrawn targets and invalid radar', () => {
  assert.equal(cockpitTraffic(model, radar, stamps, 515).length, 2);
  assert.deepEqual(cockpitTraffic(model, radar, stamps, 521), []);
  assert.deepEqual(cockpitTraffic(null, {}, stamps, 25), []);
  for (const invalid of [{_sourceInvalid: true}, {radarErrors: {radarFault: true}}])
    assert.equal(cockpitTraffic(model, {...radar, ...invalid}, stamps, 25).length, 2);
});

test('positioned camera classification replaces the native marker, adjacent vehicles remain', () => {
  const car = {kind: 'car', origin: 'calibrated_camera', state: 'confirmed', x: 16.3, y: 0.1};
  const tracks = cockpitTraffic(model, radar, stamps, 25, [car]);
  assert.equal(tracks.length, 12);
  assert.ok(tracks.includes(car));
});

test('rear geometry requires fresh coordinates and merges overlapping measurements', () => {
  const car={canValid:true,displayRearLeftDistance:9,displayRearLeftLateral:3};
  const stamp={carState:1000,radarState:1000};
  const radar={leadsLeft:[{status:true,radar:true,dRel:-9.5,yRel:3}],
    leadsCenter:[{status:true,radar:true,dRel:-12,yRel:0}]};
  const traffic=cockpitTraffic(null,radar,stamp,1100,[],car);
  assert.deepEqual(traffic.map(t=>[t.x,t.y,t.rearRadar]),[[-9,-3,true],[-12,-0,true]]);
  assert.deepEqual(cockpitTraffic(null,radar,stamp,1600,[],car),[]);
  assert.deepEqual(cockpitTraffic(null,null,stamp,1100,[],{canValid:true,leftBlindspot:true}),[]);
});

test('chase camera keeps rear targets in view on landscape and portrait screens', async () => {
  const {sceneProjection}=await import('../src/features/cockpit/scene_camera.js');
  const rearPoints=[{rearRadar:true,x:-25,y:-10},{rearRadar:true,x:-7,y:6}];
  for(const [w,h] of [[536,240],[360,720]]){
    const project=sceneProjection(w,h,{roadOverview:true,rearPoints});
    for(const {x,y} of [...rearPoints,{x:0,y:0}]){
      const [u,v]=project(x,y,1);
      assert.ok(u>=0 && u<=w && v>=0 && v<=h);
    }
  }
});

test('a turn cue expires when the route ends or instructions stop updating', async () => {
  const {navigationCue}=await import('../src/features/cockpit/navigation_cue.js');
  const nav={nGoPosDist:4500,xTurnInfo:2,xDistToTurn:190};
  assert.equal(navigationCue(nav,20),'→ 190 m');
  assert.equal(navigationCue(nav,2000),'');
  assert.equal(navigationCue({...nav,nGoPosDist:0},20),'');
});

test('two close measured tracks pass the ego car while a third stays behind', async () => {
  const {clusterProjection}=await import('../src/features/cockpit/kia_cluster.js');
  const project=clusterProjection(840,400);
  for(const x of [-18,-6,-.5,0,.5,1,8,19]){
    const cars=[[41,x,3.1],[42,x-1.5,3.2],[43,-20,-3.5]];
    const leads=cars.map(([radarTrackId,dRel,yRel])=>({status:true,radar:true,radarTrackId,dRel,yRel}));
    const traffic=cockpitTraffic(null,{leadsLeft:leads.slice(0,2),leadsRight:leads.slice(2)},stamps,25);
    assert.equal(traffic.length,3);
    for(const [id,d,y] of cars){
      const target=traffic.find(t=>t.id===`radar:${id}`);
      assert.equal(target.x,d);
      const [px,py]=project(d,-y);
      assert.ok(px>0 && px<840 && py>0 && py<400);
      assert.equal(px<420,y>0);
      assert.equal(py>project(0,0)[1],d<0);
    }
  }
});

test('C4 observations replace colocated camera and measured radar once, independently of vehicle ID order', async () => {
  const {roadModelKind}=await import('../src/features/drive/contents/vision/hud/road_model_selection.js');
  const detected=[['motorcycle',11.52,-2,null],['person',12.52,-2,.4],['bus',25,4,null],['truck',40,4,null]];
  const local=[{id:'bike',kind:'motorcycle',state:'confirmed',x:10.2,y:-2},{id:'rider',kind:'person',state:'confirmed',x:11,y:-2}];
  const radar={leadsLeft:[[10,1],[11,2],[16,3]].map(([dRel,radarTrackId])=>({dRel,yRel:2,radar:true,status:true,radarTrackId})),
    leadOne:{status:true,radar:false,dRel:32,yRel:0}};
  const lights=[[32,3,5,true,'green',.82]];
  const run=rows=>sceneTargets({tracks:cockpitTraffic(null,radar,stamps,25,local,null,[],rows,lights)});
  for(const rows of [detected,detected.toReversed()]){
    const actual=run(rows);
    assert.deepEqual(actual.map(t=>t.kind).sort(),['bus','motorcycle','person','traffic light','truck','unknown']);
    assert.equal(actual.find(t=>t.kind==='motorcycle').x,10);
    assert.equal(actual.find(t=>t.kind==='person').x,11);
    assert.equal(actual.find(t=>t.kind==='unknown').x,16);
    assert.equal(actual.find(t=>t.kind==='traffic light').height,5);
    for(const t of actual.filter(t=>t.origin==='device_scene'))assert.equal(roadModelKind(t),t.kind);
  }
  assert.equal(cockpitTraffic(null,radar,stamps,25,[],null,[],[]).filter(t=>t.kind==='unknown').length,3);
});

test('Kia canvas draws motorcycle wheels, pedestrian body and a generic vehicle for radar', async () => {
  const {drawKiaCluster}=await import('../src/features/cockpit/kia_cluster.js');
  const fills=[];
  const ctx=new Proxy({fill(){fills.push(this.fillStyle);}}, {get:(obj,key)=>obj[key]??(()=>{})});
  const canvas={width:800,height:400,clientWidth:800,clientHeight:400,getContext:()=>ctx};
  const cars=cockpitTraffic(null,{leadsRight:[{status:true,radar:true,dRel:18,yRel:-3}]},
    stamps,25,[],null,[],[['person',10,-1,null],['motorcycle',12,-2,null]]);
  drawKiaCluster(canvas,cars,null,null,null,{},false);
  assert.ok(fills.includes('#76899b'));
  assert.ok(fills.includes('#344454'));
  assert.ok(!fills.includes('#eef3f5'));
  const withRadar=fills.length;
  fills.length=0;
  drawKiaCluster(canvas,cars.filter(t=>!t.nativeVehicleMarker),null,null,null,{},false);
  assert.ok(withRadar-fills.length>20);  // the vehicle mesh, not a three-face marker
});


test('device-only home preview and live scene share calibrated rows until exposure expiry', async () => {
  const {createDrivingIntent}=await import('../src/features/cockpit/driving_intent.js');
  let now=10;
  const sceneObjects=[['car',15,1,.5],['motorcycle',10,-1,null],['person',10,-1,null]];
  const feed=createDrivingIntent(async url=>{
    assert.equal(url,'/api/planner/status?display=1');
    return {ok:true,json:async()=>({sceneObjects,sceneTtlMs:180})};
  },()=>now);
  feed.update(true);
  await new Promise(resolve=>setImmediate(resolve));
  function targets(local){
    return sceneTargets({tracks:cockpitTraffic(null,null,{},now,local,null,[],feed.read().sceneObjects)});
  }
  const home=targets([]);
  assert.deepEqual(home.map(t=>t.kind).sort(),['car','motorcycle','person']);
  const live=targets([{id:'local',kind:'motorcycle',state:'confirmed',x:8.48,y:-1}]);
  assert.deepEqual(live.map(t=>[t.kind,t.x,t.y]),home.map(t=>[t.kind,t.x,t.y]));
  now+=180;
  assert.deepEqual(targets([]),[]);
});

test('standing front radar targets are not drawn, unless the camera recognizes them', () => {
  const lead=(radarTrackId,dRel,yRel)=>({status:true,radar:true,radarTrackId,dRel,yRel});
  const radar={leadOne:lead(9,40,0),leadsRight:[lead(5,20,-5),lead(6,30,-5)],leadsLeft:[lead(7,25,3.5)]};
  const ids=(rows,standing)=>cockpitTraffic(null,radar,stamps,25,[],null,[],rows,[],[],standing).map(t=>[t.kind,t.x]);
  assert.deepEqual(ids([],[5,6]),[['unknown',40],['unknown',25]]);
  assert.deepEqual(ids([['car',21.52,5,null,'radar:5',400,-29]],[5,6]),[['unknown',40],['unknown',25],['car',20]]);
  // A rail that is as far away as a car does not move that car
  assert.deepEqual(ids([['car',22.52,5,null]],[5,6]),[['unknown',40],['unknown',25],['car',21]]);
  assert.deepEqual(ids([['car',22.52,5,null]],[]).filter(t=>t[0]==='car'),[['car',20]]);
  assert.equal(ids([],undefined).length,4);
});

test('a vehicle handed from the front to the rear sensors keeps its class and is drawn once', () => {
  const run=(rows,corners=[])=>cockpitTraffic(null,null,{},25,[],null,corners,rows);
  const [alone]=run([['motorcycle',3.52,3.2,null,'handover:4',400,-5]]);
  assert.deepEqual([alone.kind,alone.x,alone.y],['motorcycle',2,3.2]);
  const behind=run([['motorcycle',-6.48,3.2,null,'handover:4',400,-5]],[[-8,3.2],[-20,3.2]]);
  assert.deepEqual(behind.map(t=>[t.kind,t.x,t.rearRadar]),[['motorcycle',-8,true],['unknown',-20,true]]);
});
