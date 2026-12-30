import test from 'node:test';
import assert from 'node:assert/strict';
import {createStopCalls} from '../src/features/cab/voice.js';
import {KINDS,skyOf,spokenPlace} from '../src/features/navigator/format.js';

const noodle={latitude:25.05,longitude:121.52,place_name:'麵店，臺北市中山區'},charge={latitude:25.1,longitude:121.5,place_name:'充電站'};
const at=(place,north=0)=>({lat:place.latitude+north/111195,lng:place.longitude});

test('a stop is announced once when it is near and once when it is reached',()=>{
  const calls=createStopCalls(),say=(stops,position,active=true)=>calls.update({stops,goal:'台北101，臺北市',active,position,lang:'zh-tw'});
  assert.equal(say([noodle,charge],at(noodle,2000)),'');
  assert.equal(say([noodle,charge],at(noodle,250)),'即將抵達中途點，麵店');
  assert.equal(say([noodle,charge],at(noodle,100)),'');
  assert.equal(say([charge],at(noodle,40)),'已抵達中途點，麵店。接著前往充電站');
  assert.equal(say([charge],at(charge,200)),'即將抵達中途點，充電站');
  assert.equal(say([],at(charge,30)),'已抵達中途點，充電站。接著前往台北101');
  assert.equal(say([],at(charge,30)),'');
});
test('stops changed by hand, a new page and no position say nothing',()=>{
  const calls=createStopCalls(),say=(stops,position)=>calls.update({stops,goal:'家',active:true,position,lang:'zh-tw'});
  assert.equal(say([charge],at(noodle)),''); // the page was opened after the first stop
  assert.equal(say([noodle,charge],null),'');
  assert.equal(say([charge],at(charge,9000)),''); // the first one was taken out far away
  assert.equal(say(undefined,at(noodle)),'');assert.equal(say([],at(noodle)),'');
});
test('every language has both sentences',()=>{
  for(const lang of ['zh-tw','zh','en','ko']){
    const calls=createStopCalls(),one=calls.update({stops:[noodle],goal:'',active:true,position:at(noodle),lang}),two=calls.update({stops:[],goal:'',active:true,position:at(noodle),lang});
    assert.ok(one.includes('麵店')&&two.includes('麵店')&&!/undefined/.test(one+two));
  }
});
test('food and coffee can be asked for',()=>{
  assert.deepEqual([KINDS.food,KINDS.cafe],['美食','咖啡']);
  assert.deepEqual(spokenPlace('附近的美食'),{kind:'food'});assert.deepEqual(spokenPlace('找咖啡廳'),{kind:'cafe'});
});
test('weather codes in words',()=>{
  assert.deepEqual([0,2,3,45,51,61,80,71,95].map(skyOf),['晴','晴時多雲','多雲','霧','毛毛雨','雨','雨','雪','雷雨']);
});
