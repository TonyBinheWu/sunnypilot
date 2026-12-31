import test from 'node:test';
import assert from 'node:assert/strict';
import * as T from 'three';
import {SIZE,createReverseGround,createReverseView,plainSpaces,readSeen,reverseWay} from '../src/features/cockpit/reverse_view.js';
import {createDrivingIntent} from '../src/features/cockpit/driving_intent.js';

const steering=[16,2.9],gear=gearShifter=>({gearShifter});
const run=(view,car,seconds)=>{let v=0;for(let i=0;i<seconds*20;i++)v=view.update(car,.05);return v;};
const bits=list=>{const raw=new Uint8Array(SIZE*SIZE/8);for(const i of list)raw[i>>3]|=128>>(i%8);return btoa(String.fromCharCode(...raw));};

test('the view opens in reverse, waits in park and closes when we drive on',()=>{
  const view=createReverseView();
  assert.equal(run(view,gear('drive'),1),0);
  assert.equal(run(view,gear('reverse'),.15),0); // the lever only passes it
  assert.equal(run(view,gear('drive'),.5),0);
  assert.equal(run(view,gear('reverse'),2),1);
  assert.equal(run(view,null,1),1); // a short gap
  assert.equal(run(view,gear('park'),15),1);
  assert.equal(run(view,gear('park'),8),0);assert.equal(view.shown,false);
  run(view,gear('reverse'),2);assert.equal(run(view,gear('drive'),2),0);
  run(view,gear('reverse'),2);assert.equal(run(view,null,5),0);
});

test('the way back is straight, or turns to the side of the steering wheel',()=>{
  const [left,right]=reverseWay(0,steering);
  assert.equal(left.length,21);
  assert.ok(left.every(p=>Math.abs(p[1]+.95)<1e-6)&&right.every(p=>Math.abs(p[1]-.95)<1e-6));
  assert.ok(Math.abs(left[0][0]+2.35)<1e-6&&Math.abs(left[20][0]+7.35)<1e-6);
  const [a,b]=reverseWay(300,steering),[c,d]=reverseWay(-300,steering);
  assert.ok(a[20][1]<-2.5&&b[20][1]<0&&c[20][1]>0&&d[20][1]>2.5); // wheel to the left: the tail goes to the left
  assert.ok(Math.abs(a[20][1]+d[20][1])<1e-6);
  // The rear axle turns around one point: both lines keep their distance from it
  const bend=Math.tan(300/16*Math.PI/180)/2.9,far=p=>Math.hypot(p[0]+1.45,p[1]+1/bend);
  for(const line of [a,b])for(const p of line)assert.ok(Math.abs(far(p)-far(line[0]))<1e-6);
  for(const bad of [[NaN,steering],[10,null],[10,[16]],[10,[0,2.9]]])assert.deepEqual(reverseWay(...bad),[]);
});

test('behind us no space is called free',()=>{
  assert.deepEqual(plainSpaces(['marked','taken','nearest','free'].map(state=>({state}))).map(s=>s.state),['marked','taken','marked','marked']);
});

test('seen ground is read strictly',()=>{
  const seen=readSeen({bits:bits([0,9,SIZE*SIZE-1]),pose:[1,2,.1]});
  assert.deepEqual([...seen.cells].flatMap((v,i)=>v?[i]:[]),[0,9,SIZE*SIZE-1]);
  for(const bad of [null,{},{bits:'%%',pose:[0,0,0]},{bits:btoa('ab'),pose:[0,0,0]},{bits:bits([]),pose:[0,0]},{bits:bits([]),pose:[0,0,NaN]}])assert.equal(readSeen(bad),null);
});

test('the feed moves the seen ground on while we back up',async()=>{
  let now=1000;
  const data={speedKph:3.6,reversing:true,steering,parkingSpaces:[[1,[[-5,1],[-5,3],[-9,3],[-9,1]],0,null]],parkingSeen:{bits:bits([3]),pose:[0,0,Math.PI/2]}};
  const feed=createDrivingIntent(async()=>({ok:true,json:async()=>data}),()=>now);
  feed.update(now);await new Promise(r=>setTimeout(r,5));
  now+=400;
  const {seen,steering:told}=feed.reversing();
  assert.ok(Math.abs(seen.pose[1]+.4)<1e-9&&Math.abs(seen.pose[0])<1e-9);assert.deepEqual(told,steering);
  assert.ok(Math.abs(feed.spaces()[0].corners[0][0]+4.6)<1e-9); // it comes nearer
  now+=5000;assert.equal(feed.reversing().seen,null);
});

test('the ground is only drawn while the view is open',()=>{
  const ground=createReverseGround(T);
  ground.update(null);assert.equal(ground.group.visible,false);
  ground.update({level:1,seen:readSeen({bits:bits([5]),pose:[0,0,0]}),way:reverseWay(100,steering)},{night:true});
  assert.equal(ground.group.visible,true);assert.ok(ground.group.children.every(m=>m.visible));
  ground.update({level:1,seen:null,way:[]});
  assert.equal(ground.group.children[0].material.uniforms.known.value,0);assert.equal(ground.group.children[1].visible,false);
  ground.dispose();
});
