import test from 'node:test';
import assert from 'node:assert/strict';
import {createLaneChangePath} from '../src/features/drive/contents/vision/lane_change_path.js';
import {pathChevrons} from '../src/features/drive/contents/vision/hud/road_scene_style.js';
import {roadModelKind} from '../src/features/drive/contents/vision/hud/road_model_selection.js';
import {signalIndicators,signalModel} from '../src/features/drive/contents/vision/hud/traffic_signal.js';
import {createSceneModels} from '../src/features/drive/contents/vision/hud/scene_3d_models.js';
import {cockpitDisplayTraffic} from '../src/features/cockpit/traffic.js';
import {createDrivingIntent} from '../src/features/cockpit/driving_intent.js';

const x=[0,2,5,10,15,20,25,30,40,60];
const line=y=>({x,y:x.map(()=>y),z:x.map(()=>0)});
const model=(direction,state=2,frameId=0,shift=0)=>({
  frameId,meta:{laneChangeDirection:direction,laneChangeState:state},
  laneLines:[-5.4,-1.8,1.8,5.4].map(y=>line(y+shift)),laneLineProbs:[.88,.9,.9,.88],position:line(0)
});

test('lane change is display-only, smooth in both directions and keeps the new lane after crossing',()=>{
  for(const [direction,side] of [['left',-1],['right',1]]){
    const show=createLaneChangePath(),m=model(direction,'laneChangeStarting',20);
    const result=show(m);
    assert.equal(result.y[1],0);
    assert.ok(result.y[4]*side>0 && result.y[4]*side<2);
    assert.ok(Math.abs(result.y.at(-1)-side*3.6)<1e-6);
    assert.deepEqual(m.position,line(0));
    assert.notDeepEqual(pathChevrons(result),pathChevrons(show(model(direction,2,21))));
    const curved=model(direction,2,22);
    curved.position=result;
    assert.deepEqual(show(curved).y.at(-1),result.y.at(-1));
    for(const [i,shift] of [-1,-1.75,1.75,1,.2].entries()){
      const next=show(model(direction,2,23+i,shift*side));
      assert.ok(Math.abs(side*next.y.at(-1)-(shift<0?3.6+shift:shift))<1e-6);
    }
    show(model(direction,3,28,.2*side));
    const done=model(direction,3,44);
    assert.equal(show(done),done.position);
  }
});

test('no lateral animation while waiting, with poor geometry or beyond the observed road edge',()=>{
  for(const m of [model(1,1),model(2,0),model(0),{...model(1),laneLines:[]},
    {...model(1),laneLineProbs:[0,0,0,0]}, {...model(2),roadEdges:[line(-5),line(2)],roadEdgeStds:[.1,.1]}]){
    assert.equal(createLaneChangePath()(m),m.position);
  }
});

test('vehicle models keep measured classes and do not change raw radar classifications',()=>{
  const rows=[['truck',20,0],['person',9,-4],['motorcycle',12,2],['van',30,0]];
  const tracks=cockpitDisplayTraffic(null,null,{},50,[],null,[[6,0]],rows);
  assert.deepEqual(tracks.map(roadModelKind),['mpv','truck','motorcycle','person','sedan']);
  assert.equal(tracks.at(-1).kind,'unknown');
});

test('a positioned signal suppresses the HUD duplicate, no depth uses the same lamp state',()=>{
  const signalHint=[true,'unknown',.5],signalHeads=[[32,1,5,false,'red',.16]];
  assert.deepEqual(signalIndicators({signalHint,signalHeads}),[]);
  const [head]=cockpitDisplayTraffic(null,null,{},50,[],null,[],[],signalHeads);
  assert.equal(head.kind,'traffic light');
  assert.equal(signalModel(head).index,0);
  assert.equal(signalIndicators({signalHint})[0].index,-1);
  assert.equal(signalIndicators({signalHeads:[['bearing',.1,.1,true,'green',.84]]})[0].index,2);
  assert.equal(signalIndicators({},[{signalState:[{color:'yellow'}]}])[0].index,1);
  const models=createSceneModels();
  try{
    const a=models.get('signalHead:red'),b=models.get('signalHead:red');
    assert.notEqual(a,b);
    assert.equal(a.children[0].geometry,b.children[0].geometry);
    assert.equal(a.children.length,2);
    assert.equal(models.get('signalHead:unknown').children.length,1);
  }finally{models.dispose();}
});

test('signal lifetime is independent from camera vehicles and expired signals clear',async()=>{
  let at=0;
  const feed=createDrivingIntent(async()=>({ok:true,json:async()=>({signalHint:[true,'unknown',.5],signalHintTtlMs:80})}),()=>at);
  feed.update(true);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(signalIndicators(feed.read()).length,1);
  at=80;
  assert.equal(signalIndicators(feed.read()).length,0);
  feed.clear();
});
