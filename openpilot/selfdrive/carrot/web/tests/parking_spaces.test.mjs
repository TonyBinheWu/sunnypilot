import test from 'node:test';
import assert from 'node:assert/strict';
import * as T from 'three';
import {createParkingSpaces,spaceCorners} from '../src/features/drive/contents/vision/hud/parking_spaces.js';
import {createDrivingIntent} from '../src/features/cockpit/driving_intent.js';

const square=[[4,3],[4,8],[6.5,8],[6.5,3]];
const doc={createElement:()=>({getContext:()=>null})};

test('spaces lie beside the drawn car and only free ones carry a sign',()=>{
  assert.ok(Math.abs(spaceCorners(square)[0][0]-4.83)<1e-9);
  assert.equal(spaceCorners([[1,2]]),null);assert.equal(spaceCorners([[1,2],[1,NaN],[2,2],[2,1]]),null);
  const shown=createParkingSpaces(T,doc);
  assert.equal(shown.update([{corners:square,state:'nearest'},{corners:square.map(([x,y])=>[x+3,y]),state:'taken'},{corners:null}]),2);
  const seen=()=>shown.group.children.filter(o=>o.visible).length;
  assert.equal(seen(),5);
  assert.equal(shown.update([{corners:square,state:'taken'}]),1);assert.equal(seen(),2);
  assert.equal(shown.update([{corners:square,state:'nearest'},{corners:square,state:'free'},{corners:square,state:'marked'}]),3);assert.equal(seen(),8);
  assert.equal(shown.update([]),0);assert.equal(seen(),0);
  shown.dispose();assert.equal(shown.group.children.length,0);
});

test('spaces stay through a late answer, move on with the car and end after a while',async()=>{
  let now=1000,data={speedKph:18,parkingSpaces:[[7,square,2],[8,[[1,2]],0],[9,square,1]]};
  const feed=createDrivingIntent(async()=>data?{ok:true,json:async()=>data}:{ok:false},()=>now);
  const poll=async()=>{feed.update(true);for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));};
  assert.deepEqual(feed.spaces(),[]);
  await poll();data=null;now+=400;await poll();
  assert.deepEqual(feed.spaces().map(s=>[s.id,s.state,s.corners[0]]),[[7,'nearest',[2,3]],[9,'taken',[2,3]]]);
  now+=2300;assert.deepEqual(feed.spaces(),[]);
  data={speedKph:0,parkingSpaces:[[7,square,3,null],[9,square,1,['van',1.5]]]};await poll();
  assert.deepEqual(feed.spaces().map(s=>[s.state,s.vehicle]),[['free',undefined],['taken',{kind:'van',heading:1.5}]]);
});
