import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import * as T from 'three';
import {createSteadyTracks,fading,FADE_IN,FADE_OUT,HOLD} from '../src/features/cockpit/steady_tracks.js';
import {createFader} from '../src/features/cockpit/fade_materials.js';
import {sceneTargets} from '../src/features/drive/contents/vision/hud/scene_3d.js';
const car=(id,x,y,more={})=>({id,kind:'car',x,y,...more});

test('results five times a second in changing order become smooth ways of the same two cars',()=>{
  const steady=createSteadyTracks(),ways=new Map();
  for(let t=0;t<4000;t+=50){
    const s=Math.floor(t/200)*.2,a=[40-3*s,-3.4],b=[30-3*s,0],order=Math.floor(t/200)%2;
    const rows=[order?a:b,order?b:a].map(([x,y],i)=>car('device:'+i,x,y));
    for(const o of steady(rows,t)){if(!ways.has(o.id))ways.set(o.id,[]);ways.get(o.id).push(o.x);}
  }
  assert.equal(ways.size,2);
  for(const way of ways.values())for(let i=20;i<way.length;i++)assert.ok(Math.abs(way[i]-way[i-1])<.3,`${way[i-1]} -> ${way[i]}`);
});

test('a short gap does not flash, a vehicle that is gone moves on and fades out as on the C3X and C4',()=>{
  const steady=createSteadyTracks();let x;
  for(let t=0;t<=1000;t+=50)x=steady([car('radar:4',25-t/100,0)],t)[0]?.x;
  const way=[];for(let t=1050;t<2400;t+=50)way.push([t-1000,steady([],t)[0]]);
  for(const [gone,o] of way.filter(([gone])=>gone<HOLD))assert.ok(o.opacity===1&&o.lost,`${gone}`);
  const out=way.filter(([gone,o])=>gone>=HOLD&&o).map(([,o])=>o.opacity);
  assert.ok(out.length>=6&&out.every((v,i)=>v<1&&(!i||v<out[i-1])),String(out));
  assert.equal(way.filter(([gone])=>gone>HOLD+FADE_OUT*1000+50).some(([,o])=>o),false);
  assert.ok(way[10][1].x<x-1,'it does not stop where it was seen last');
});

test('the times are those of the device',()=>{
  const source=readFileSync(new URL('../../../ui/onroad/scene_steady.py',import.meta.url),'utf8');
  assert.equal(Number(/^HOLD = ([.\d]+)/m.exec(source)[1])*1000,HOLD);
  assert.deepEqual(/^FADE_IN, FADE_OUT = ([.\d]+), ([.\d]+)/m.exec(source).slice(1).map(Number),[FADE_IN,FADE_OUT]);
});

test('a vehicle found while driving fades in, one that another sensor takes over stays the same',()=>{
  const steady=createSteadyTracks();steady([],0);
  const shown=[];let id;
  for(let t=50;t<=1000;t+=50){const [o]=steady([car('radar:4',30,0)],t);if(o){shown.push(o.opacity);id=o.id;}}
  assert.ok(shown[0]<.5&&shown.at(-1)===1&&fading([{opacity:shown[0]}])&&!fading([{opacity:1},{}]));
  const taken=steady([car('device:0',34.5,.8)],1050);
  assert.equal(taken.length,1);assert.equal(taken[0].id,id);assert.equal(taken[0].opacity,1);assert.ok(taken[0].x<33);
});

test('traffic lights do not fade',()=>{
  const steady=createSteadyTracks(),lamp={id:'signal:1',kind:'traffic light',x:40,y:3};
  for(let t=0;t<500;t+=50)assert.equal(steady([lamp],t)[0].opacity,undefined);
  assert.equal(steady([],800).length,1);assert.equal(steady([],1000).length,0);
});

test('while it fades a vehicle may pass us, a measured one keeps its limits',()=>{
  const at=(x,more)=>sceneTargets({tracks:[car('radar:1',x,2,{state:'confirmed',...more})]}).length;
  assert.equal(at(-3),0);assert.equal(at(-3,{opacity:.5}),1);assert.equal(at(80,{opacity:.5}),1);assert.equal(at(-90,{opacity:.5}),0);
});

test('only the fading vehicle is see-through, its paint is given back and the copy used again',()=>{
  const fader=createFader(21),paint=new T.MeshBasicMaterial(),a=new T.Mesh(new T.BufferGeometry(),paint),b=new T.Mesh(a.geometry,paint);
  fader.apply(a,1);assert.equal(a.material,paint);
  fader.apply(a,.4);const copy=a.material;
  assert.equal(copy.opacity,.4);assert.equal(copy.transparent,true);assert.equal(a.renderOrder,21);assert.equal(b.material,paint);assert.equal(paint.opacity,1);
  fader.restore(a);assert.equal(a.material,paint);assert.equal(a.renderOrder,0);
  fader.apply(b,.2);assert.equal(b.material,copy);assert.equal(copy.opacity,.2);
  fader.dispose();
});

test('anything near is there at once, a distant glimpse is not',()=>{
  const first=o=>createSteadyTracks()([o],0).length;
  assert.equal(first(car('device:0',9,1)),1);assert.equal(first(car('device:0',-8,3,{rearRadar:true})),1);
  assert.equal(first(car('radar:9',60,0)),0);assert.equal(first(car('device:0',45,-6)),0);
});

test('one wrong picture does not turn a car into a truck, a lasting one does',()=>{
  const steady=createSteadyTracks();let kind;
  for(let t=0;t<2000;t+=50)[{kind}]=steady([car('radar:1',12,0,{kind:t===1000?'truck':'car'})],t),assert.equal(kind,'car');
  for(let t=2000;t<3000;t+=50)[{kind}]=steady([car('radar:1',12,0,{kind:'truck'})],t);
  assert.equal(kind,'truck');
});

test('a number the radar gives to another vehicle is not dragged across the road, the input stays as it was',()=>{
  const steady=createSteadyTracks(),a=Object.freeze(car('radar:3',60,3));
  for(let t=0;t<500;t+=50)steady([a],t);
  const shown=steady([car('radar:3',14,-3)],500).find(o=>o.sourceId==='radar:3'&&o.x<20);
  assert.equal(shown.x,14);assert.equal(shown.y,-3);
});

test('reflections, two radars and the estimate of the camera are one vehicle, neighbours stay',()=>{
  const steady=createSteadyTracks();let out=[];
  const row=(id,kind,x,y,more={})=>({id,kind,x,y,...more});
  const real=[row('radar:9','unknown',8,-3.4),row('device:7','motorcycle',12,1.7),...[0,1,2].map(i=>row('device:1'+i,'car',10+2.6*i,6.5))];
  for(let t=0,i=0;t<3000;t+=50,i++){
    const same=[row('radar:1','unknown',20,0),row('radar:2','unknown',21.6,.4),row('corner4','unknown',23.8,-.5)].filter((_,k)=>(i+k)%5);
    out=steady([...same,row('device:0','truck',23,.3),...real],1000+t).filter(o=>o.opacity>.3);
    if(t>1000)assert.equal(out.length,6,`${t} ${out.map(o=>o.kind+o.x.toFixed(1))}`);
  }
  assert.equal(out.find(o=>Math.abs(o.x-20)<2&&Math.abs(o.y)<1).kind,'truck');
});

test('a hidden vehicle is remembered and stays the same, with the times of the C3X and C4',()=>{
  const near={id:'radar:1',kind:'car',x:15,y:0},far={id:'radar:2',kind:'truck',x:40,y:.3},ours={speed:15,turn:0},steady=createSteadyTracks();let out;
  for(let t=0;t<2000;t+=50)out=steady([near,far],t,ours);
  const key=out.find(o=>o.kind==='truck').id;
  for(let t=2000;t<5000;t+=50){out=steady([near],t,ours);assert.ok(out.some(o=>o.id===key&&Math.abs(o.x-40)<1&&o.lost));}
  out=steady([near,{id:'radar:9',kind:'unknown',x:41,y:.3}],5000,ours);assert.equal(out.length,2);assert.equal(out.find(o=>o.id===key).kind,'truck');
  const python=readFileSync(new URL('../../../ui/onroad/scene_steady.py',import.meta.url),'utf8'),script=readFileSync(new URL('../src/features/cockpit/steady_tracks.js',import.meta.url),'utf8');
  const py=name=>Number(new RegExp(`\\b${name}(?:, \\w+)* = (-?[.\\d]+)`).exec(python)[1]),js=name=>Number(new RegExp(`\\b${name}=(-?[.\\d]+)`).exec(script)[1]);
  assert.equal(js('MEMORY'),py('MEMORY')*1000);assert.equal(js('ASLEEP'),py('ASLEEP')*1000);assert.equal(js('LOOK'),py('LOOK')*1000);assert.equal(js('HALF'),py('HALF'));
  assert.match(python,/GAP_MEMORY, REAR_MEMORY = \(-7\., 11\.\), \(1\.3, 5\.5\), 2\.5, 2\./);assert.match(script,/GAP=\[-7,11\],GAP_SIDE=\[1\.3,5\.5\],GAP_MEMORY=2500,REAR_MEMORY=2000/);
});
