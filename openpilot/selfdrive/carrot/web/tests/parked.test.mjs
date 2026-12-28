import test from 'node:test';
import assert from 'node:assert/strict';
import {parkVehicles,standsIn} from '../src/features/cockpit/parked.js';
import {parkedX,displayed} from '../src/features/cockpit/spacing.js';
import {spaceCorners} from '../src/features/drive/contents/vision/hud/parking_spaces.js';

const corners=[[6,3],[6,8.3],[8.5,8.3],[8.5,3]],heading=Math.PI/2;
const taken={id:4,corners,state:'taken',vehicle:{kind:'car',heading}};
const track=(x,y=5.4,kind='car')=>({id:'t'+x,kind,x:x-1.52,y,state:'confirmed'});

test('a car in a taken space is drawn once, in the middle and along it',()=>{
  const out=parkVehicles([track(20),track(6.3),track(6.3,5.4,'person')],[taken,{id:5,corners:corners.map(([x,y])=>[x+2.5,y]),state:'free'}]);
  assert.equal(out.length,3);
  const parked=out.find(o=>o.parked);
  assert.equal(parked.heading,heading);assert.equal(parked.y,5.65);
  const drawn=spaceCorners(corners).reduce((a,p)=>a+p[0],0)/4;
  assert.ok(Math.abs(parkedX(parked.x)-drawn)<1e-9&&Math.abs(displayed(parked,{ego:1}).x-drawn)<1e-9);
});

test('cars in the next space or driving past stay as they were measured',()=>{
  assert.equal(standsIn(taken,track(9)),false);
  assert.equal(standsIn(taken,track(6.3,0)),false);
  const tracks=[track(9),track(6.3,0)];
  assert.equal(parkVehicles(tracks,[{...taken,vehicle:undefined}]),tracks);
  assert.equal(parkVehicles(tracks,[taken]).length,3);
});
