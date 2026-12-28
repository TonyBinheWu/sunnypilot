import test from 'node:test';
import assert from 'node:assert/strict';
import {createDayNight,keepRoute} from '../src/features/cab/steady_link.js';

test('a weak link does not flash between day and night',()=>{
  const shade=createDayNight(),seen=new Set();
  // The clock of the screen says day, the device says night but answers only now and then
  assert.equal(shade(0,{choice:'device',light:null,hour:13}).night,false);
  for(let at=100;at<20000;at+=100)seen.add(shade(at,{choice:'device',light:at%700<300?{night:true,tunnel:false}:null,hour:13}).night);
  assert.deepEqual([...seen],[true]);
  assert.equal(shade(60000,{choice:'device',light:null,hour:13}).night,true);
  assert.equal(shade(20000+700000,{choice:'device',light:null,hour:13}).known,false);
});

test('the colours follow a lasting change, a tunnel and the choice of the driver',()=>{
  const shade=createDayNight(),day={night:false,tunnel:false},night={night:true,tunnel:false};
  assert.equal(shade(0,{choice:'device',light:day,hour:22}).night,false);
  for(let at=100;at<3000;at+=100)assert.equal(shade(at,{choice:'device',light:at%500?night:day,hour:22}).night,false);
  let at=3100;for(;at<=6100;at+=100)shade(at,{choice:'device',light:night,hour:22});
  assert.equal(shade(at,{choice:'device',light:night,hour:22}).night,true);
  assert.equal(shade(at+100,{choice:'light',light:night,hour:22}).night,false);
  assert.equal(shade(at+200,{choice:'device',light:day,hour:12}).night,false);
  assert.equal(shade(at+300,{choice:'device',light:{night:true,tunnel:true},hour:12}).night,true);
  assert.equal(shade(at+400,{choice:'dark',light:day,hour:12}).night,true);
});

test('the guidance stays through a gap and ends with the destination or after a while',()=>{
  const answer={coordinates:[[121,25],[121.1,25]],instruction:{distance:200},id:3},none={coordinates:[],instruction:null},empty={coordinates:[],instruction:null,id:0};
  const route=keepRoute(none,answer,1000,true);
  assert.equal(route.at,1000);
  assert.equal(keepRoute(route,null,5000,true),route);assert.equal(keepRoute(route,empty,5000,true),route);
  assert.deepEqual(keepRoute(route,null,5000,false),none);assert.deepEqual(keepRoute(route,empty,11000,true),none);
  assert.equal(keepRoute(route,{...answer,id:4},5000,true).id,4);
  // The next turn is missing for a moment, as after another calculation: it stays, but not for long
  const turn={distance:300},told=keepRoute(none,{...answer,instruction:turn},1000,true),gap=keepRoute(told,{...answer,instruction:null,id:5},3000,true);
  assert.equal(gap.instruction,turn);assert.equal(gap.id,5);
  assert.equal(keepRoute(gap,{...answer,instruction:null,id:5},5500,true).instruction,null);
});

test('automatic follows the light outside, not the colours chosen for the device',()=>{
  const shade=createDayNight();
  assert.equal(shade(0,{choice:'device',light:{night:true,tunnel:false,ambient:false},hour:12}).night,false);
  assert.equal(createDayNight()(0,{choice:'device',light:{night:false,tunnel:false,ambient:true},hour:12}).night,true);
});
