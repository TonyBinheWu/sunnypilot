import assert from 'node:assert/strict';
import test from 'node:test';
import {metricLayout,serviceFresh,birdScene,canEditMetrics,drawBirdScene} from '../src/features/drive/contents/vision/hud/tesla_view.js';
import {drawRainbowRibbon} from '../src/features/drive/contents/vision/rainbow_ribbon.js';
import {quotaSummary} from '../src/features/tools/recording_quota.js';

test('metric persistence clamps positions and size; malformed layouts preserve usable defaults',()=>{
  assert.deepEqual(metricLayout('{"speed":[2,-1,9]}').speed,[1,0,2.2]);
  for(const bad of ['null','[]','bad','{"speed":[null,0,1]}'])assert.equal(metricLayout(bad).speed.length,3);
});
test('stale and parked data cannot become bird-view objects and metric editing requires parking or replay',()=>{
  const model={position:{x:[0,10],y:[0,1]}},radar={leadOne:{status:true,dRel:20,yRel:0}};
  const target={CarrotOverlayState:{modelV2:model,radarState:radar},CarrotHudState:{carState:{gearShifter:'park',vEgo:0}},
    CarrotStateReceivedAtMonotonic:{modelV2:1000,radarState:900,carState:1000}};
  assert.equal(birdScene(target,1500).model,model);
  assert.equal(birdScene(target,3000).model,null);
  assert.equal(birdScene(target,3000).radar,null);
  assert.equal(canEditMetrics(target,1500),true);
  assert.equal(canEditMetrics(target,3000),false);
  target.CarrotHudState.carState.gearShifter='drive';assert.equal(canEditMetrics(target,1500),false);
  target.CarrotDeviceRuntimeState={isOffroad:true};assert.equal(birdScene(target,1500).model,null);
  target.CarrotVisionReplay={status:()=>({active:true})};assert.equal(birdScene(target,3000).model,model);
});
test('the rainbow is one ribbon whose colors run away from the car, on both renderers',()=>{
  const left=[],right=[],project=x=>({x:640,y:360+900/x});for(const x of [3,6,12,25,50]){left.push({x:640-900/x,y:360+900/x});right.push({x:640+900/x,y:360+900/x});}
  const draws=[],stops=[],geometry={drawPolygon:(...a)=>draws.push(a)},context={createLinearGradient:()=>{const own=[];stops.push(own);return {addColorStop:(at,color)=>own.push([at,color])};}};
  const options={context,project,reach:50,now:0};
  assert.equal(drawRainbowRibbon(geometry,{left,right},options),true);assert.equal(draws.length,stops.length);
  const ribbon=stops.at(-1);assert.ok(ribbon.length>20);assert.deepEqual(ribbon.map(s=>s[0]),ribbon.map(s=>s[0]).sort((a,b)=>a-b));
  assert.ok(new Set(ribbon.map(s=>s[1])).size>20,'no stripes'); // and it fades towards the end
  const alpha=c=>Number(c.match(/([\d.]+)\)$/)[1]);assert.ok(alpha(ribbon[0][1])>alpha(ribbon.at(-1)[1])*4);assert.deepEqual(draws.at(-1)[0],[...left,...right.slice().reverse()]);
  const before=ribbon[3][1];drawRainbowRibbon(geometry,{left,right},{...options,now:900});assert.notEqual(stops.at(-1)[3][1],before);
  draws.length=0;assert.equal(drawRainbowRibbon(geometry,{left,right},{...options,gpu:true}),true);assert.ok(draws.length>20&&draws.every(d=>/^rgba\(\d+,\d+,\d+,[\d.]+\)$/.test(d[1])&&d[0].every(p=>Number.isFinite(p.x+p.y))));
  draws.length=0;for(const bad of [{left:[],right:[]},{left,right:[]},null])assert.equal(drawRainbowRibbon(geometry,bad,options),false);
  assert.equal(drawRainbowRibbon(geometry,{left,right},{...options,project:()=>null}),false);assert.equal(draws.length,0);
});
test('bird-view uses supplied finite model geometry and actual detected leads only',()=>{
  const calls=[];const ctx=new Proxy({}, {get:(t,k)=>t[k]||((...a)=>calls.push([k,...a])),set:(t,k,v)=>{t[k]=v;return true;}});
  drawBirdScene(ctx,800,400,{model:{position:{x:[0,10,NaN],y:[0,1,2]},laneLines:[]},radar:{leadOne:{status:false,dRel:20,yRel:0}}});
  assert.ok(calls.flat().every(v=>typeof v!=='number'||Number.isFinite(v)));
  assert.equal(calls.filter(c=>c[0]==='strokeRect').length,1); // ego, not an invented lead
});
test('quota status distinguishes missing, disabled, expired and blocked cleanup',()=>{
  const text=(k,f)=>f;
  assert.match(quotaSummary({available:false},text),/Waiting/);
  assert.match(quotaSummary({enabled:false},text),/disabled/);
  const view=quotaSummary({enabled:true,percent:50,updatedAt:1,groups:[{usedPercent:51,overQuota:true}]},text,200000);
  assert.match(view,/outdated/);assert.match(view,/51%/);assert.match(view,/protected/);
});
